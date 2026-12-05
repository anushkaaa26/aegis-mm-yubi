from __future__ import annotations

import time

from aegis.config import load_config
from aegis.eval.runner import run_episode
from aegis.risk.shield import RiskShield
from aegis.types import BookLevel, BookSnapshot, FillEvent, MarketState, ProposedQuotes, Side


def test_kill_switch_overshoot_bounded_by_cap_times_jump() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)

    # Build a position up to +10 lots at mid=10000
    b0 = BookSnapshot(1, 1, (BookLevel(9999, 20),), (BookLevel(10001, 20),))
    st0 = MarketState(1, 1, b0, 0, 0.0, 1)
    cmds = shield.approve(st0, ProposedQuotes(9999, 5, 10002, 2))
    buy_cmds = [c for c in cmds if c.side is Side.BUY]
    assert buy_cmds
    shield.on_fill(
        FillEvent(2, 2, "fill-1", buy_cmds[0].order_id, "aegis_mm", Side.BUY, 9999, 10, True, 0.0)
    )

    # Price drops sharply by 70 ticks (exceeding max_drawdown_ticks=600 at 10 lots -> 700 tick loss)
    jump_ticks = 70
    b_jump = BookSnapshot(3, 3, (BookLevel(9929, 20),), (BookLevel(9931, 20),))
    st_jump = MarketState(3, 3, b_jump, shield.position, shield.cash_ticks, 3)
    pnl_before = shield.mark_to_market_pnl(10000.0)
    pnl_after = shield.mark_to_market_pnl(9930.0)
    overshoot = max(0.0, pnl_before - pnl_after)

    shield.approve(st_jump, ProposedQuotes(9929, 2, 9931, 2))
    assert shield.kill_switch_active is True
    assert overshoot <= cfg.risk.position_cap_lots * jump_ticks


def test_high_throughput_10x_step_budget() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    t0 = time.perf_counter()
    res = run_episode(cfg, "aegis_mm", "calm_balanced", seed=101, steps=2000)
    elapsed = time.perf_counter() - t0
    assert len(res.event_log_hash) == 64
    assert elapsed < 10.0
