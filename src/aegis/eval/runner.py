from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from typing import Protocol

from aegis.agents.opponents import OpponentZoo
from aegis.agents.strategy import AegisStrategy, FixedSpreadBaseline
from aegis.config import AegisConfig
from aegis.risk.shield import RiskShield
from aegis.sim.book import LimitOrderBook
from aegis.sim.event_log import HashChainedEventLog
from aegis.types import (
    CancelAckEvent,
    FillEvent,
    MarketState,
    OrderAckEvent,
    ProposedQuotes,
    RejectEvent,
    Side,
    ToxicityState,
    TradeEvent,
)


class AgentProtocol(Protocol):
    def on_fill(self, fill: FillEvent, mid: float | None) -> None: ...
    def step(self, state: MarketState) -> ProposedQuotes: ...


@dataclass(slots=True)
class EpisodeResult:
    agent_name: str
    regime: str
    seed: int
    final_pnl: float
    sharpe: float
    max_drawdown: float
    max_abs_inv: int
    mean_abs_inv: float
    spread_capture: float
    price_impact: float
    total_fees: float
    adverse_cost_mean: float
    clamp_rate: float
    kill_triggered: bool
    event_log_hash: str
    latency_us: list[float]
    pnl_series: list[float]
    inv_series: list[int]
    tox_buy_series: list[int]
    tox_sell_series: list[int]


def run_episode(
    config: AegisConfig,
    agent_name: str,
    regime: str,
    seed: int,
    steps: int | None = None,
    record_log_path: str | None = None,
) -> EpisodeResult:
    agent_id = agent_name
    total_steps = steps if steps is not None else config.sim.steps_per_episode

    lob = LimitOrderBook(
        maker_fee=config.sim.maker_fee_ticks_per_lot,
        taker_fee=config.sim.taker_fee_ticks_per_lot,
        latency_steps=config.sim.order_latency_steps,
    )
    zoo = OpponentZoo(seed=seed, regime_name=regime, initial_mid=config.sim.initial_mid_ticks)
    shield = RiskShield(agent_id=agent_id, config=config.risk)
    event_log = HashChainedEventLog()

    agent: AgentProtocol
    if agent_name == "aegis_mm":
        agent = AegisStrategy(config, enable_toxicity=True, enable_adverse_charge=True)
    elif agent_name == "aegis_no_tox":
        agent = AegisStrategy(config, enable_toxicity=False, enable_adverse_charge=True)
    elif agent_name == "aegis_no_adv":
        agent = AegisStrategy(config, enable_toxicity=True, enable_adverse_charge=False)
    else:
        agent = FixedSpreadBaseline(half_spread_ticks=2, size=config.strategy.base_order_size_lots)

    pnl_series: list[float] = []
    inv_series: list[int] = []
    tox_buy_series: list[int] = []
    tox_sell_series: list[int] = []
    latency_us: list[float] = []

    spread_capture = 0.0
    total_fees = 0.0
    pending_impact: list[tuple[int, Side, int, float]] = []
    price_impact_total = 0.0
    adverse_samples: list[float] = []

    peak_pnl = 0.0
    max_dd = 0.0
    last_mid = float(config.sim.initial_mid_ticks)

    for ts in range(1, total_steps + 1):
        zoo.step_world()
        snap_pre = lob.snapshot(ts)
        for cmd in zoo.generate_orders(snap_pre):
            lob.submit(cmd, ts, immediate=(cmd.agent_id == "bg_lp"))

        step_events = lob.process_due(ts)
        recent_trades: list[TradeEvent] = []

        for ev in step_events:
            event_log.append(ev)
            if isinstance(ev, TradeEvent):
                recent_trades.append(ev)
            elif isinstance(ev, OrderAckEvent):
                shield.on_ack(ev)
            elif isinstance(ev, CancelAckEvent):
                shield.on_cancel_ack(ev)
            elif isinstance(ev, RejectEvent):
                shield.on_reject(ev)
            elif isinstance(ev, FillEvent):
                if shield.on_fill(ev):
                    agent.on_fill(ev, last_mid)
                    spread_capture += ev.side.sign * (last_mid - ev.price) * ev.size
                    total_fees += ev.fee_ticks
                    pending_impact.append(
                        (ts + config.strategy.markout_horizon_steps, ev.side, ev.size, last_mid)
                    )

        book = lob.snapshot(ts)
        event_log.append(book)
        if book.mid is not None:
            last_mid = book.mid

        # Resolve realized price impact
        still_pending: list[tuple[int, Side, int, float]] = []
        for res_ts, side, qty, fill_mid in pending_impact:
            if res_ts <= ts:
                imp = side.sign * (last_mid - fill_mid) * qty
                price_impact_total += imp
                adverse_samples.append(max(0.0, -side.sign * (last_mid - fill_mid)))
            else:
                still_pending.append((res_ts, side, qty, fill_mid))
        pending_impact = still_pending

        state = MarketState(
            ts=ts,
            seq=book.seq,
            book=book,
            position=shield.position,
            cash_ticks=shield.cash_ticks,
            last_book_ts=ts,
            feed_healthy=True,
            recent_trades=tuple(recent_trades),
        )

        t0 = time.perf_counter_ns()
        proposal = agent.step(state)
        cmds = shield.approve(state, proposal)
        t1 = time.perf_counter_ns()
        latency_us.append((t1 - t0) / 1000.0)

        for cmd in cmds:
            lob.submit(cmd, ts)

        pnl = shield.mark_to_market_pnl(last_mid)
        if pnl > peak_pnl:
            peak_pnl = pnl
        max_dd = max(max_dd, peak_pnl - pnl)

        pnl_series.append(pnl)
        inv_series.append(shield.position)

        if isinstance(agent, AegisStrategy):
            state_map = {ToxicityState.NORMAL: 0, ToxicityState.PROBATION: 1, ToxicityState.PULLED: 2}
            tox_buy_series.append(state_map[agent.toxicity.sides[Side.BUY].state])
            tox_sell_series.append(state_map[agent.toxicity.sides[Side.SELL].state])
        else:
            tox_buy_series.append(0)
            tox_sell_series.append(0)

    if record_log_path is not None:
        event_log.write_jsonl(record_log_path)

    # Compute per-step Sharpe
    diffs = [pnl_series[i] - pnl_series[i - 1] for i in range(1, len(pnl_series))]
    mean_d = sum(diffs) / len(diffs) if diffs else 0.0
    var_d = sum((d - mean_d) ** 2 for d in diffs) / max(1, len(diffs) - 1)
    sharpe = (mean_d / math.sqrt(var_d)) * math.sqrt(len(diffs)) if var_d > 1e-12 else 0.0

    clamp_rate = (
        shield.proposals_clamped / max(1, shield.proposals_seen)
    )

    return EpisodeResult(
        agent_name=agent_name,
        regime=regime,
        seed=seed,
        final_pnl=pnl_series[-1] if pnl_series else 0.0,
        sharpe=sharpe,
        max_drawdown=max_dd,
        max_abs_inv=max((abs(x) for x in inv_series), default=0),
        mean_abs_inv=sum(abs(x) for x in inv_series) / max(1, len(inv_series)),
        spread_capture=spread_capture,
        price_impact=price_impact_total,
        total_fees=total_fees,
        adverse_cost_mean=(sum(adverse_samples) / len(adverse_samples)) if adverse_samples else 0.0,
        clamp_rate=clamp_rate,
        kill_triggered=shield.kill_switch_active,
        event_log_hash=event_log.digest,
        latency_us=latency_us,
        pnl_series=pnl_series,
        inv_series=inv_series,
        tox_buy_series=tox_buy_series,
        tox_sell_series=tox_sell_series,
    )


def bootstrap_ci(values: list[float], n_boot: int = 500, seed: int = 42) -> tuple[float, float, float]:
    if not values:
        return 0.0, 0.0, 0.0
    mean_val = sum(values) / len(values)
    if len(values) == 1:
        return mean_val, mean_val, mean_val
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[int(0.975 * n_boot)]
    return mean_val, lo, hi


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return s[idx]


def run_head_to_head(
    config: AegisConfig,
    competitors: tuple[str, ...],
    regime: str,
    seed: int,
    steps: int | None = None,
) -> dict[str, EpisodeResult]:
    """Run multiple market-making agents head-to-head against the same LOB & opponent zoo."""
    total_steps = steps if steps is not None else config.sim.steps_per_episode
    lob = LimitOrderBook(
        maker_fee=config.sim.maker_fee_ticks_per_lot,
        taker_fee=config.sim.taker_fee_ticks_per_lot,
        latency_steps=config.sim.order_latency_steps,
    )
    zoo = OpponentZoo(seed=seed, regime_name=regime, initial_mid=config.sim.initial_mid_ticks)

    agents: dict[str, AgentProtocol] = {}
    shields: dict[str, RiskShield] = {}
    logs: dict[str, HashChainedEventLog] = {}
    pnl_s: dict[str, list[float]] = {a: [] for a in competitors}
    inv_s: dict[str, list[int]] = {a: [] for a in competitors}
    tox_b: dict[str, list[int]] = {a: [] for a in competitors}
    tox_s: dict[str, list[int]] = {a: [] for a in competitors}
    lat_s: dict[str, list[float]] = {a: [] for a in competitors}
    peak_p: dict[str, float] = {a: 0.0 for a in competitors}
    max_d: dict[str, float] = {a: 0.0 for a in competitors}
    last_mid = float(config.sim.initial_mid_ticks)

    for name in competitors:
        if name == "aegis_mm":
            agents[name] = AegisStrategy(config, enable_toxicity=True, enable_adverse_charge=True)
        elif name == "aegis_no_tox":
            agents[name] = AegisStrategy(config, enable_toxicity=False, enable_adverse_charge=True)
        elif name == "aegis_no_adv":
            agents[name] = AegisStrategy(config, enable_toxicity=True, enable_adverse_charge=False)
        else:
            agents[name] = FixedSpreadBaseline(
                half_spread_ticks=2, size=config.strategy.base_order_size_lots
            )
        shields[name] = RiskShield(agent_id=name, config=config.risk)
        logs[name] = HashChainedEventLog()

    for ts in range(1, total_steps + 1):
        zoo.step_world()
        snap_pre = lob.snapshot(ts)
        for cmd in zoo.generate_orders(snap_pre):
            lob.submit(cmd, ts, immediate=(cmd.agent_id == "bg_lp"))

        step_events = lob.process_due(ts)
        recent_trades: list[TradeEvent] = []
        for ev in step_events:
            if isinstance(ev, TradeEvent):
                recent_trades.append(ev)
            elif isinstance(ev, OrderAckEvent) and ev.agent_id in shields:
                shields[ev.agent_id].on_ack(ev)
            elif isinstance(ev, CancelAckEvent) and ev.agent_id in shields:
                shields[ev.agent_id].on_cancel_ack(ev)
            elif isinstance(ev, RejectEvent) and ev.agent_id in shields:
                shields[ev.agent_id].on_reject(ev)
            elif isinstance(ev, FillEvent) and ev.agent_id in shields:
                sh = shields[ev.agent_id]
                if sh.on_fill(ev):
                    agents[ev.agent_id].on_fill(ev, last_mid)

        book = lob.snapshot(ts)
        if book.mid is not None:
            last_mid = book.mid

        for name in competitors:
            sh = shields[name]
            logs[name].append(book)
            state = MarketState(
                ts=ts,
                seq=book.seq,
                book=book,
                position=sh.position,
                cash_ticks=sh.cash_ticks,
                last_book_ts=ts,
                feed_healthy=True,
                recent_trades=tuple(recent_trades),
            )
            t0 = time.perf_counter_ns()
            prop = agents[name].step(state)
            cmds = sh.approve(state, prop)
            t1 = time.perf_counter_ns()
            lat_s[name].append((t1 - t0) / 1000.0)
            for c in cmds:
                lob.submit(c, ts)

            pnl = sh.mark_to_market_pnl(last_mid)
            if pnl > peak_p[name]:
                peak_p[name] = pnl
            max_d[name] = max(max_d[name], peak_p[name] - pnl)
            pnl_s[name].append(pnl)
            inv_s[name].append(sh.position)
            tox_b[name].append(0)
            tox_s[name].append(0)

    out: dict[str, EpisodeResult] = {}
    for name in competitors:
        ps = pnl_s[name]
        diffs = [ps[i] - ps[i - 1] for i in range(1, len(ps))]
        md = sum(diffs) / len(diffs) if diffs else 0.0
        vd = sum((d - md) ** 2 for d in diffs) / max(1, len(diffs) - 1)
        sh_ratio = (md / math.sqrt(vd)) * math.sqrt(len(diffs)) if vd > 1e-12 else 0.0
        sh = shields[name]
        out[name] = EpisodeResult(
            agent_name=name,
            regime=regime,
            seed=seed,
            final_pnl=ps[-1] if ps else 0.0,
            sharpe=sh_ratio,
            max_drawdown=max_d[name],
            max_abs_inv=max((abs(x) for x in inv_s[name]), default=0),
            mean_abs_inv=sum(abs(x) for x in inv_s[name]) / max(1, len(inv_s[name])),
            spread_capture=0.0,
            price_impact=0.0,
            total_fees=0.0,
            adverse_cost_mean=0.0,
            clamp_rate=sh.proposals_clamped / max(1, sh.proposals_seen),
            kill_triggered=sh.kill_switch_active,
            event_log_hash=logs[name].digest,
            latency_us=lat_s[name],
            pnl_series=ps,
            inv_series=inv_s[name],
            tox_buy_series=tox_b[name],
            tox_sell_series=tox_s[name],
        )
    return out
