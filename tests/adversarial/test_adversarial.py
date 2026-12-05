from __future__ import annotations

from aegis.adapter.tournament import TournamentAdapter
from aegis.agents.strategy import AegisStrategy
from aegis.config import load_config
from aegis.risk.shield import RiskShield
from aegis.types import (
    BookLevel,
    BookSnapshot,
    MarketState,
    OrderAction,
    ProposedQuotes,
)


def test_crossed_and_locked_book_cancels_all() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    strat = AegisStrategy(cfg)
    shield = RiskShield("aegis_mm", cfg.risk)

    # First place valid quotes
    healthy = MarketState(
        1, 1, BookSnapshot(1, 1, (BookLevel(9999, 5),), (BookLevel(10001, 5),)), 0, 0.0, 1
    )
    cmds1 = shield.approve(healthy, strat.step(healthy))
    assert any(c.action is OrderAction.NEW for c in cmds1)

    # Now feed crossed book (bid >= ask)
    crossed = MarketState(
        2, 2, BookSnapshot(2, 2, (BookLevel(10002, 5),), (BookLevel(10001, 5),)), 0, 0.0, 2
    )
    prop = strat.step(crossed)
    assert prop.cancel_all is True
    cmds2 = shield.approve(crossed, prop)
    assert all(c.action is OrderAction.CANCEL for c in cmds2)


def test_feed_silence_triggers_cancel_all() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)

    ok_book = BookSnapshot(1, 1, (BookLevel(9999, 5),), (BookLevel(10001, 5),))
    shield.approve(MarketState(1, 1, ok_book, 0, 0.0, last_book_ts=1), ProposedQuotes(9998, 2, 10002, 2))

    # Advance ts past stale_feed_steps without new book
    stale_ts = 1 + cfg.risk.stale_feed_steps + 5
    cmds = shield.approve(
        MarketState(stale_ts, 2, ok_book, 0, 0.0, last_book_ts=1),
        ProposedQuotes(9998, 2, 10002, 2),
    )
    assert len(cmds) == 2 and all(c.action is OrderAction.CANCEL for c in cmds)


def test_quote_flood_rate_limit_enforced() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    shield = RiskShield("aegis_mm", cfg.risk)
    ok_book = BookSnapshot(1, 1, (BookLevel(9999, 5),), (BookLevel(10001, 5),))

    new_orders = 0
    for i in range(cfg.risk.max_orders_per_window + 20):
        # Alternate prices to force re-quoting every call inside the same window
        p_bid = 9995 + (i % 3)
        cmds = shield.approve(
            MarketState(1, i, ok_book, 0, 0.0, 1),
            ProposedQuotes(p_bid, 1, None, 0),
        )
        new_orders += sum(1 for c in cmds if c.action is OrderAction.NEW)

    assert new_orders <= cfg.risk.max_orders_per_window


def test_adapter_gap_detection_marks_feed_unhealthy() -> None:
    adapter = TournamentAdapter(max_reorder_buffer=2)
    b1 = BookSnapshot(1, 1, (BookLevel(9999, 5),), (BookLevel(10001, 5),))
    assert len(adapter.ingest(b1)) == 1

    # Skip seq 2 and send 3, 4, 5 -> exceeds reorder buffer -> gap detected
    for s in (3, 4, 5):
        adapter.ingest(BookSnapshot(s, s, (BookLevel(9999, 5),), (BookLevel(10001, 5),)))

    assert adapter.gap_detected is True
    assert adapter.feed_healthy is False


def test_sniper_jump_triggers_cooldown() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    strat = AegisStrategy(cfg)

    b1 = BookSnapshot(1, 1, (BookLevel(9999, 5),), (BookLevel(10001, 5),))
    strat.step(MarketState(1, 1, b1, 0, 0.0, 1))

    # Sudden 20-tick jump
    b2 = BookSnapshot(2, 2, (BookLevel(10019, 5),), (BookLevel(10021, 5),))
    prop = strat.step(MarketState(2, 2, b2, 0, 0.0, 2))
    assert prop.cancel_all is True
    assert prop.reason == "jump_cooldown"
