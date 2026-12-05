from __future__ import annotations

from dataclasses import replace

from aegis.adapter.live_client import run_tcp_session
from aegis.adapter.mock_server import MockExchangeTCPServer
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
    Side,
)


def _book(ts: int, bid: int, ask: int, bsz: int = 10, asz: int = 10) -> BookSnapshot:
    return BookSnapshot(ts, ts, (BookLevel(bid, bsz),), (BookLevel(ask, asz),))


def test_partial_fill_dedup_and_cancel_race_headroom() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)

    st1 = MarketState(1, 1, _book(1, 9999, 10001), 0, 0.0, 1)
    cmds = shield.approve(st1, ProposedQuotes(9999, 4, 10001, 4))
    buy_ord = next(c for c in cmds if c.action is OrderAction.NEW and c.side is Side.BUY)
    sell_ord = next(c for c in cmds if c.action is OrderAction.NEW and c.side is Side.SELL)

    fill_ev = FillEvent(2, 2, "exec-dup-1", buy_ord.order_id, "aegis_mm", Side.BUY, 9999, 2, True, -0.04)
    assert shield.on_fill(fill_ev) is True
    # Duplicate exec_id must be ignored
    assert shield.on_fill(fill_ev) is False
    assert shield.position == 2

    shield.on_cancel_ack(CancelAckEvent(3, 3, sell_ord.order_id, "aegis_mm", 4))
    assert shield.open_sell_qty == 0
    assert shield.position + shield.open_buy_qty <= cfg.risk.position_cap_lots
    assert -shield.position + shield.open_sell_qty <= cfg.risk.position_cap_lots


def test_crossed_book_cancels_all_quotes() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)
    crossed = _book(2, 10003, 10001)
    st = MarketState(2, 2, crossed, 0, 0.0, 2)
    cmds = shield.approve(st, ProposedQuotes(9999, 3, 10002, 3))
    assert all(c.action is OrderAction.CANCEL for c in cmds)


def test_kill_switch_unwind_emits_only_reduce_only_orders() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)
    shield.position = 8
    shield.peak_pnl_ticks = 1000.0
    shield.cash_ticks = -80000.0

    st = MarketState(5, 5, _book(5, 9999, 10001), shield.position, shield.cash_ticks, 5)
    cmds = shield.approve(st, ProposedQuotes(9999, 5, 10001, 5))
    assert shield.kill_switch_active is True
    new_cmds = [c for c in cmds if c.action is OrderAction.NEW]
    assert new_cmds
    assert all(c.reduce_only and c.side is Side.SELL for c in new_cmds)


def test_single_edit_position_cap_change_enforced_immediately() -> None:
    base = load_config("config/default.yaml", "risk_adjusted")
    tight_cfg = replace(base, risk=replace(base.risk, position_cap_lots=2, order_size_cap_lots=5))
    shield = RiskShield("aegis_mm", tight_cfg.risk)

    st = MarketState(1, 1, _book(1, 9999, 10001), 0, 0.0, 1)
    cmds = shield.approve(st, ProposedQuotes(9999, 5, 10001, 5))
    buys = [c for c in cmds if c.action is OrderAction.NEW and c.side is Side.BUY]
    assert len(buys) == 1
    assert buys[0].size == 2
    assert shield.position + buys[0].size <= tight_cfg.risk.position_cap_lots


def test_deterministic_replay_hash_parity() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    r1 = run_episode(cfg, "aegis_mm", "sniper_jump", seed=202, steps=120)
    r2 = run_episode(cfg, "aegis_mm", "sniper_jump", seed=202, steps=120)
    assert r1.event_log_hash == r2.event_log_hash
    assert r1.final_pnl == r2.final_pnl


def test_live_tcp_client_end_to_end_with_mock_server() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    srv = MockExchangeTCPServer([_book(1, 9999, 10001), _book(2, 10000, 10002)])
    srv.start()
    try:
        summary = run_tcp_session(srv.host, srv.port, cfg, timeout_s=0.4, max_retries=0)
    finally:
        srv.stop()

    assert summary.events_ingested >= 2
    assert summary.commands_sent >= 1
    assert summary.kill_triggered is False
