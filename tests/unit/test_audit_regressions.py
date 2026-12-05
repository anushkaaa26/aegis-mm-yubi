from __future__ import annotations

from dataclasses import replace

import math

from aegis.agents.estimators import OnlineEstimators
from aegis.agents.strategy import AegisStrategy
from aegis.agents.toxicity import ToxicityMachine
from aegis.config import load_config
from aegis.risk.shield import RiskShield
from aegis.types import (
    BookLevel,
    BookSnapshot,
    MarketState,
    OrderAction,
    ProposedQuotes,
    Side,
    ToxicityState,
)


def _book(ts: int, bid: int, ask: int, bsz: int = 10, asz: int = 10) -> BookSnapshot:
    return BookSnapshot(
        seq=ts,
        ts=ts,
        bids=(BookLevel(bid, bsz),),
        asks=(BookLevel(ask, asz),),
    )


def test_entry1_widening_spread_does_not_change_toxicity_markout() -> None:
    """Entry 1: Markout is price impact only; captured spread cannot feed back."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    est_tight = OnlineEstimators(cfg.strategy)
    est_wide = OnlineEstimators(cfg.strategy)

    # Same mid=10000 at fill, different fill prices (tight vs wide quote)
    est_tight.register_own_fill(ts=1, side=Side.BUY, fill_price=9999, mid=10000.0)
    est_wide.register_own_fill(ts=1, side=Side.BUY, fill_price=9995, mid=10000.0)

    # Mid drops to 9996 at t + h
    h = cfg.strategy.markout_horizon_steps
    b = _book(ts=1 + h, bid=9995, ask=9997)
    est_tight.update_book(1 + h, b)
    est_wide.update_book(1 + h, b)

    assert math.isclose(est_tight.adverse_cost[Side.BUY], est_wide.adverse_cost[Side.BUY])


def test_entry2_buy_reducing_short_passes_shield() -> None:
    """Entry 2: P + B <= cap allows a buy that reduces a short position even at -cap."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)
    shield.position = -cfg.risk.position_cap_lots  # at max short

    state = MarketState(
        ts=10,
        seq=10,
        book=_book(10, 9999, 10001),
        position=shield.position,
        cash_ticks=0.0,
        last_book_ts=10,
    )
    proposal = ProposedQuotes(bid_price=9999, bid_size=2, ask_price=10001, ask_size=2)
    cmds = shield.approve(state, proposal)

    buys = [c for c in cmds if c.action is OrderAction.NEW and c.side is Side.BUY]
    sells = [c for c in cmds if c.action is OrderAction.NEW and c.side is Side.SELL]
    assert len(buys) == 1 and buys[0].size == 2
    assert len(sells) == 0


def test_entry3_fair_value_features_are_non_collinear() -> None:
    """Entry 3: RLS uses [imbalance, signed_flow] (2 linearly independent features)."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    est = OnlineEstimators(cfg.strategy)
    est.update_book(1, _book(1, 9999, 10001, bsz=20, asz=5))
    f1 = est._prev_features
    assert f1 is not None
    # Positive imbalance, zero signed flow -> independent axes
    assert f1[0] > 0.0 and f1[1] == 0.0


def test_entry4_inventory_skew_uses_lots_not_normalized_cap() -> None:
    """Entry 4: Reservation price skew depends on q in lots, independent of position_cap."""
    base_cfg = load_config("config/default.yaml", "risk_adjusted")
    cfg = replace(
        base_cfg,
        strategy=replace(base_cfg.strategy, gamma=0.05, tau_horizon_steps=3.0),
    )
    s1 = AegisStrategy(cfg)
    state_flat = MarketState(1, 1, _book(1, 9999, 10001), 0, 0.0, 1)
    state_long = MarketState(1, 1, _book(1, 9999, 10001), 10, 0.0, 1)

    q_flat = s1.step(state_flat)
    s2 = AegisStrategy(cfg)
    q_long = s2.step(state_long)

    assert q_flat.bid_price is not None and q_long.bid_price is not None
    assert q_long.bid_price < q_flat.bid_price


def test_entry5_toxicity_decays_with_zero_fills_and_resumes() -> None:
    """Entry 5: Pulled side decays every step and transitions PULLED -> PROBATION -> NORMAL."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    tm = ToxicityMachine(cfg.strategy)

    # Spike buy adverse cost to trigger PULLED
    tm.step({Side.BUY: 10.0, Side.SELL: 0.1})
    assert tm.sides[Side.BUY].state is ToxicityState.PULLED

    # Zero fills: keep stepping; pulled side must decay and recover
    saw_probation = False
    for _ in range(300):
        tm.step({Side.BUY: 10.0, Side.SELL: 0.1})
        if tm.sides[Side.BUY].state is ToxicityState.PROBATION:
            saw_probation = True
            # Once in probation, assume flow normalized
            break

    assert saw_probation
    for _ in range(cfg.strategy.tox_probation_steps + 2):
        tm.step({Side.BUY: cfg.strategy.adverse_prior_ticks, Side.SELL: 0.1})
    assert tm.sides[Side.BUY].state is ToxicityState.NORMAL


def test_entry6_volatility_does_not_collapse_on_tick_grid() -> None:
    """Entry 6: Quiet market then volatility spike; sigma stays >= floor and recovers."""
    cfg = load_config("config/default.yaml", "risk_adjusted")
    est = OnlineEstimators(cfg.strategy)

    # 200 quiet steps (0-tick moves)
    for t in range(1, 201):
        est.update_book(t, _book(t, 9999, 10001))
    assert est.sigma >= cfg.strategy.vol_min_ticks

    # Volatility spike (3-tick alternating moves)
    sigma_before = est.sigma
    for t in range(201, 240):
        shift = 3 if t % 2 == 0 else 0
        est.update_book(t, _book(t, 9999 + shift, 10001 + shift))
    assert est.sigma > sigma_before * 1.5
