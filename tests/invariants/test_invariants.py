from __future__ import annotations

import math
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule

from aegis.adapter.schema import load_jsonl_events
from aegis.agents.estimators import OnlineEstimators
from aegis.agents.strategy import AegisStrategy
from aegis.config import load_config
from aegis.eval.runner import run_episode
from aegis.risk.shield import RiskShield
from aegis.types import (
    BookLevel,
    BookSnapshot,
    CancelAckEvent,
    FillEvent,
    MarketState,
    OrderAction,
    ProposedQuotes,
    RejectEvent,
)


def _book(ts: int, bid: int, ask: int) -> BookSnapshot:
    return BookSnapshot(
        seq=ts, ts=ts, bids=(BookLevel(bid, 10),), asks=(BookLevel(ask, 10),)
    )


class HostileExchangeMachine(RuleBasedStateMachine):
    """Hypothesis stateful test steering shield toward position cap & drawdown kill."""

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config("config/default.yaml", "risk_adjusted")
        self.shield = RiskShield("aegis_mm", self.cfg.risk)
        self.ts = 1
        self.mid = 10000
        self.exec_seq = 0

    def _assert_invariants(self) -> None:
        cap = self.cfg.risk.position_cap_lots
        # Invariant 1: P + B <= cap and -P + S <= cap
        assert self.shield.position + self.shield.open_buy_qty <= cap
        assert -self.shield.position + self.shield.open_sell_qty <= cap
        assert abs(self.shield.position) <= cap
        # Invariant 6: accounting identity
        pnl = self.shield.mark_to_market_pnl(float(self.mid))
        assert math.isclose(pnl, self.shield.cash_ticks + self.shield.position * self.mid)

    @rule(
        bid_off=st.integers(min_value=1, max_value=10),
        ask_off=st.integers(min_value=1, max_value=10),
        bid_sz=st.integers(min_value=0, max_value=12),
        ask_sz=st.integers(min_value=0, max_value=12),
        mid_move=st.integers(min_value=-15, max_value=15),
    )
    def propose_quotes(
        self, bid_off: int, ask_off: int, bid_sz: int, ask_sz: int, mid_move: int
    ) -> None:
        self.ts += 1
        self.mid = max(500, self.mid + mid_move)
        state = MarketState(
            ts=self.ts,
            seq=self.ts,
            book=_book(self.ts, self.mid - 1, self.mid + 1),
            position=self.shield.position,
            cash_ticks=self.shield.cash_ticks,
            last_book_ts=self.ts,
        )
        prop = ProposedQuotes(
            bid_price=self.mid - bid_off,
            bid_size=bid_sz,
            ask_price=self.mid + ask_off,
            ask_size=ask_sz,
        )
        was_killed = self.shield.kill_switch_active
        cmds = self.shield.approve(state, prop)

        # Invariant 2: no risk-increasing order after kill switch
        if was_killed:
            for c in cmds:
                if c.action is OrderAction.NEW:
                    assert c.reduce_only is True

        # Invariant 3: integer grid prices
        for c in cmds:
            if c.action is OrderAction.NEW:
                assert isinstance(c.price, int) and c.price > 0
        self._assert_invariants()

    @rule(partial_frac=st.floats(min_value=0.1, max_value=1.0), dup=st.booleans())
    def hostile_fill(self, partial_frac: float, dup: bool) -> None:
        if not self.shield._orders:
            return
        oid = next(iter(self.shield._orders))
        tracked = self.shield._orders[oid]
        qty = max(1, int(math.floor(tracked.size * partial_frac)))
        self.exec_seq += 1
        fill = FillEvent(
            seq=self.ts,
            ts=self.ts,
            exec_id=f"ex-{self.exec_seq}",
            order_id=oid,
            agent_id="aegis_mm",
            side=tracked.side,
            price=tracked.price,
            size=qty,
            is_maker=True,
            fee_ticks=0.0,
        )
        pos_before = self.shield.position
        assert self.shield.on_fill(fill) is True
        # Invariant 5: duplicate fill never double-fills
        if dup:
            assert self.shield.on_fill(fill) is False
            assert self.shield.position == pos_before + tracked.side.sign * qty
        self._assert_invariants()

    @rule()
    def random_cancel_or_reject(self) -> None:
        if not self.shield._orders:
            return
        oid = next(iter(self.shield._orders))
        if self.ts % 2 == 0:
            self.shield.on_cancel_ack(CancelAckEvent(self.ts, self.ts, oid, "aegis_mm", 0))
        else:
            self.shield.on_reject(RejectEvent(self.ts, self.ts, oid, "aegis_mm", "hostile"))
        self._assert_invariants()


TestHostileExchange = HostileExchangeMachine.TestCase
TestHostileExchange.settings = settings(max_examples=40, stateful_step_count=30)


def test_invariant_7_and_8_determinism_and_replay_hash(tmp_path: Path) -> None:
    """Invariants 7 & 8: Same seed+config -> identical event-log hash; log replays cleanly."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    log_file = tmp_path / "run1.jsonl"
    r1 = run_episode(cfg, "aegis_mm", "calm_balanced", seed=101, steps=200, record_log_path=str(log_file))
    r2 = run_episode(cfg, "aegis_mm", "calm_balanced", seed=101, steps=200)

    assert r1.event_log_hash == r2.event_log_hash
    assert math.isclose(r1.final_pnl, r2.final_pnl)

    events = load_jsonl_events(log_file)
    assert len(events) > 200


def test_invariant_9_price_shift_equivariance() -> None:
    """Invariant 9: Shifting all prices by k ticks shifts quotes by exactly k."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    s1 = AegisStrategy(cfg)
    s2 = AegisStrategy(cfg)
    k = 250

    for t in range(1, 20):
        q1 = s1.step(MarketState(t, t, _book(t, 10000, 10002), 0, 0.0, t))
        q2 = s2.step(MarketState(t, t, _book(t, 10000 + k, 10002 + k), 0, 0.0, t))
        assert q1.bid_price is not None and q2.bid_price is not None
        assert q1.ask_price is not None and q2.ask_price is not None
        assert q2.bid_price - q1.bid_price == k
        assert q2.ask_price - q1.ask_price == k


def test_invariant_10_estimators_clamped_and_prior_fallback() -> None:
    """Invariant 10: Estimators stay inside clamps and fall back to priors with few samples."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    est = OnlineEstimators(cfg.strategy)

    assert math.isclose(est.k, cfg.strategy.k_prior)
    assert math.isclose(est.sigma, cfg.strategy.vol_prior_ticks)

    # Extreme price shock
    est.update_book(1, _book(1, 10000, 10002))
    est.update_book(2, _book(2, 15000, 15002))
    assert cfg.strategy.vol_min_ticks <= est.sigma <= cfg.strategy.vol_max_ticks
    assert cfg.strategy.k_min <= est.k <= cfg.strategy.k_max
