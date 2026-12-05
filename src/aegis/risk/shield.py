from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from aegis.config import RiskConfig
from aegis.types import (
    CancelAckEvent,
    FillEvent,
    MarketState,
    OrderAckEvent,
    OrderAction,
    OrderCommand,
    ProposedQuotes,
    RejectEvent,
    Side,
)


@dataclass(slots=True)
class TrackedOrder:
    order_id: str
    side: Side
    price: int
    size: int
    pending_cancel: bool = False


class RiskShield:
    """Enforces position, drawdown, rate, price-band, and kill-switch invariants."""

    def __init__(self, agent_id: str, config: RiskConfig) -> None:
        self.agent_id = agent_id
        self.cfg = config
        self.position: int = 0
        self.cash_ticks: float = 0.0
        self.peak_pnl_ticks: float = 0.0
        self.kill_switch_active: bool = False
        self.kill_reason: str = ""
        self._orders: dict[str, TrackedOrder] = {}
        self._seen_exec_ids: set[str] = set()
        self._order_timestamps: deque[int] = deque()
        self._order_seq: int = 0
        self.proposals_seen: int = 0
        self.proposals_clamped: int = 0
        self.proposals_rejected: int = 0

    def _next_order_id(self) -> str:
        self._order_seq += 1
        return f"{self.agent_id}-ord-{self._order_seq:07d}"

    @property
    def open_buy_qty(self) -> int:
        return sum(o.size for o in self._orders.values() if o.side is Side.BUY)

    @property
    def open_sell_qty(self) -> int:
        return sum(o.size for o in self._orders.values() if o.side is Side.SELL)

    def mark_to_market_pnl(self, mark_price: float) -> float:
        return self.cash_ticks + self.position * mark_price

    def on_ack(self, event: OrderAckEvent) -> None:
        if event.agent_id != self.agent_id:
            return
        tracked = self._orders.get(event.order_id)
        if tracked is not None:
            tracked.size = event.size

    def on_cancel_ack(self, event: CancelAckEvent) -> None:
        if event.agent_id != self.agent_id:
            return
        self._orders.pop(event.order_id, None)

    def on_reject(self, event: RejectEvent) -> None:
        if event.agent_id != self.agent_id:
            return
        self._orders.pop(event.order_id, None)

    def on_fill(self, event: FillEvent) -> bool:
        if event.agent_id != self.agent_id:
            return False
        if event.exec_id in self._seen_exec_ids:
            return False
        self._seen_exec_ids.add(event.exec_id)

        tracked = self._orders.get(event.order_id)
        if tracked is None:
            self.position += event.side.sign * event.size
            self.cash_ticks -= event.side.sign * event.size * event.price
            self.cash_ticks -= event.fee_ticks
            self._trip_kill("untracked_fill_reconciliation_mismatch")
            return True

        fill_qty = min(event.size, tracked.size)
        if event.size > tracked.size:
            self._trip_kill("exchange_overfill_contract_violation")

        tracked.size -= fill_qty
        if tracked.size <= 0:
            self._orders.pop(event.order_id, None)

        self.position += event.side.sign * fill_qty
        self.cash_ticks -= event.side.sign * fill_qty * event.price
        self.cash_ticks -= event.fee_ticks
        return True

    def _trip_kill(self, reason: str) -> None:
        if not self.kill_switch_active:
            self.kill_switch_active = True
            self.kill_reason = reason

    def _cancel_all(self) -> list[OrderCommand]:
        cmds: list[OrderCommand] = []
        for o in self._orders.values():
            if not o.pending_cancel:
                o.pending_cancel = True
                cmds.append(
                    OrderCommand(
                        order_id=o.order_id,
                        agent_id=self.agent_id,
                        action=OrderAction.CANCEL,
                        side=o.side,
                    )
                )
        return cmds

    def _can_send_order(self, ts: int) -> bool:
        cutoff = ts - self.cfg.rate_window_steps
        while self._order_timestamps and self._order_timestamps[0] <= cutoff:
            self._order_timestamps.popleft()
        return len(self._order_timestamps) < self.cfg.max_orders_per_window

    def _record_order(self, ts: int, order_id: str, side: Side, price: int, size: int) -> None:
        self._order_timestamps.append(ts)
        self._orders[order_id] = TrackedOrder(
            order_id=order_id, side=side, price=price, size=size
        )

    def _check_invariants(self) -> None:
        cap = self.cfg.position_cap_lots
        assert self.position + self.open_buy_qty <= cap
        assert -self.position + self.open_sell_qty <= cap

    def _unwind_step(self, state: MarketState) -> list[OrderCommand]:
        cmds = self._cancel_all()
        if self.position == 0 or state.book.is_crossed_or_locked:
            return cmds
        if not self._can_send_order(state.ts):
            return cmds

        if self.position > 0 and state.book.best_bid is not None:
            if self.open_sell_qty > 0:
                return cmds
            qty = min(self.position, self.cfg.unwind_slice_lots, self.cfg.order_size_cap_lots)
            if qty > 0 and (-self.position + self.open_sell_qty + qty) <= self.cfg.position_cap_lots:
                oid = self._next_order_id()
                price = state.book.best_bid
                self._record_order(state.ts, oid, Side.SELL, price, qty)
                cmds.append(
                    OrderCommand(oid, self.agent_id, OrderAction.NEW, Side.SELL, price, qty, True)
                )
        elif self.position < 0 and state.book.best_ask is not None:
            if self.open_buy_qty > 0:
                return cmds
            qty = min(-self.position, self.cfg.unwind_slice_lots, self.cfg.order_size_cap_lots)
            if qty > 0 and (self.position + self.open_buy_qty + qty) <= self.cfg.position_cap_lots:
                oid = self._next_order_id()
                price = state.book.best_ask
                self._record_order(state.ts, oid, Side.BUY, price, qty)
                cmds.append(
                    OrderCommand(oid, self.agent_id, OrderAction.NEW, Side.BUY, price, qty, True)
                )
        self._check_invariants()
        return cmds

    def approve(self, state: MarketState, proposal: ProposedQuotes) -> list[OrderCommand]:
        self.proposals_seen += 1
        mid = state.book.mid
        if mid is not None and math.isfinite(mid):
            pnl = self.mark_to_market_pnl(mid)
            if pnl > self.peak_pnl_ticks:
                self.peak_pnl_ticks = pnl
            if self.peak_pnl_ticks - pnl >= self.cfg.max_drawdown_ticks:
                self._trip_kill("max_drawdown_breached")

        if self.kill_switch_active:
            return self._unwind_step(state)

        feed_stale = (state.ts - state.last_book_ts) > self.cfg.stale_feed_steps
        if (
            not state.feed_healthy
            or feed_stale
            or state.book.is_crossed_or_locked
            or mid is None
            or not math.isfinite(mid)
            or proposal.cancel_all
        ):
            self.proposals_rejected += 1
            return self._cancel_all()

        if (
            proposal.bid_price is not None
            and proposal.ask_price is not None
            and proposal.bid_price >= proposal.ask_price
        ):
            self.proposals_rejected += 1
            return self._cancel_all()

        cmds: list[OrderCommand] = []
        cap = self.cfg.position_cap_lots

        for side, target_price, target_size in (
            (Side.BUY, proposal.bid_price, proposal.bid_size),
            (Side.SELL, proposal.ask_price, proposal.ask_size),
        ):
            side_orders = [o for o in self._orders.values() if o.side is side and not o.pending_cancel]
            if (
                len(side_orders) == 1
                and target_price is not None
                and side_orders[0].price == target_price
                and side_orders[0].size == target_size
            ):
                continue

            for o in side_orders:
                o.pending_cancel = True
                cmds.append(OrderCommand(o.order_id, self.agent_id, OrderAction.CANCEL, side))

            if target_price is None or target_size <= 0:
                continue

            if abs(target_price - mid) > self.cfg.price_band_ticks:
                self.proposals_rejected += 1
                continue

            headroom = (
                cap - (self.position + self.open_buy_qty)
                if side is Side.BUY
                else cap - (-self.position + self.open_sell_qty)
            )
            clamped_size = min(target_size, self.cfg.order_size_cap_lots, headroom)
            if clamped_size < target_size:
                self.proposals_clamped += 1
            if clamped_size <= 0:
                continue

            if not self._can_send_order(state.ts):
                self.proposals_rejected += 1
                continue

            oid = self._next_order_id()
            self._record_order(state.ts, oid, side, int(target_price), int(clamped_size))
            cmds.append(
                OrderCommand(oid, self.agent_id, OrderAction.NEW, side, int(target_price), int(clamped_size))
            )

        self._check_invariants()
        return cmds
