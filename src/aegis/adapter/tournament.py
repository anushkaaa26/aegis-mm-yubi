from __future__ import annotations

from aegis.types import (
    BookSnapshot,
    FillEvent,
    MarketEvent,
    MarketState,
    TradeEvent,
)


class TournamentAdapter:
    """Normalizes exchange events with sequence ordering, gap detection, and dedup."""

    def __init__(self, max_reorder_buffer: int = 8) -> None:
        self.max_reorder_buffer = max_reorder_buffer
        self._expected_seq: int | None = None
        self._buffer: dict[int, MarketEvent] = {}
        self._seen_exec_ids: set[str] = set()
        self.feed_healthy: bool = True
        self.gap_detected: bool = False
        self.last_book: BookSnapshot | None = None
        self.last_book_ts: int = 0
        self._recent_trades: list[TradeEvent] = []

    def ingest(self, event: MarketEvent) -> list[MarketEvent]:
        """Accept an incoming event; emit ordered, deduplicated events."""
        if isinstance(event, FillEvent):
            if event.exec_id in self._seen_exec_ids:
                return []
            self._seen_exec_ids.add(event.exec_id)

        if self._expected_seq is None:
            self._expected_seq = event.seq

        if event.seq < self._expected_seq:
            return []  # stale duplicate sequence

        if event.seq > self._expected_seq:
            self._buffer[event.seq] = event
            if len(self._buffer) > self.max_reorder_buffer:
                self.gap_detected = True
                self.feed_healthy = False
            return []

        ordered: list[MarketEvent] = [event]
        self._expected_seq += 1
        while self._expected_seq in self._buffer:
            ordered.append(self._buffer.pop(self._expected_seq))
            self._expected_seq += 1

        for ev in ordered:
            if isinstance(ev, BookSnapshot):
                self.last_book = ev
                self.last_book_ts = ev.ts
            elif isinstance(ev, TradeEvent):
                self._recent_trades.append(ev)

        return ordered

    def build_state(self, ts: int, position: int, cash_ticks: float) -> MarketState | None:
        if self.last_book is None:
            return None
        trades = tuple(self._recent_trades)
        self._recent_trades.clear()
        return MarketState(
            ts=ts,
            seq=self._expected_seq or 0,
            book=self.last_book,
            position=position,
            cash_ticks=cash_ticks,
            last_book_ts=self.last_book_ts,
            feed_healthy=self.feed_healthy and not self.gap_detected,
            recent_trades=trades,
        )
