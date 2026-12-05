from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from aegis.types import (
    BookLevel,
    BookSnapshot,
    CancelAckEvent,
    FillEvent,
    MarketEvent,
    OrderAckEvent,
    OrderAction,
    OrderCommand,
    RejectEvent,
    Side,
    TradeEvent,
)


@dataclass(slots=True)
class RestingOrder:
    order_id: str
    agent_id: str
    side: Side
    price: int
    remaining: int
    ts: int


class LimitOrderBook:
    """Deterministic price-time priority LOB with integer ticks and lots."""

    def __init__(
        self,
        maker_fee: float = -0.02,
        taker_fee: float = 0.10,
        latency_steps: int = 1,
    ) -> None:
        self.maker_fee = maker_fee
        self.taker_fee = taker_fee
        self.latency_steps = max(0, latency_steps)
        self._bids: dict[int, deque[RestingOrder]] = {}
        self._asks: dict[int, deque[RestingOrder]] = {}
        self._orders: dict[str, RestingOrder] = {}
        self._pending: list[tuple[int, int, OrderCommand]] = []
        self._seq: int = 0
        self._exec_counter: int = 0
        self._arrival_counter: int = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _next_exec_id(self) -> str:
        self._exec_counter += 1
        return f"exec-{self._exec_counter:09d}"

    def submit(self, cmd: OrderCommand, current_ts: int, immediate: bool = False) -> None:
        deliver_ts = current_ts if immediate else current_ts + self.latency_steps
        self._arrival_counter += 1
        self._pending.append((deliver_ts, self._arrival_counter, cmd))

    def process_due(self, current_ts: int) -> list[MarketEvent]:
        due = [item for item in self._pending if item[0] <= current_ts]
        self._pending = [item for item in self._pending if item[0] > current_ts]
        due.sort(key=lambda x: (x[0], x[1]))

        events: list[MarketEvent] = []
        for _, _, cmd in due:
            if cmd.action is OrderAction.NEW:
                events.extend(self._handle_new(cmd, current_ts))
            elif cmd.action is OrderAction.CANCEL:
                events.extend(self._handle_cancel(cmd, current_ts))
        return events

    def _handle_new(self, cmd: OrderCommand, ts: int) -> list[MarketEvent]:
        events: list[MarketEvent] = []
        if cmd.size <= 0 or cmd.price <= 0 or cmd.order_id in self._orders:
            events.append(
                RejectEvent(
                    seq=self._next_seq(),
                    ts=ts,
                    order_id=cmd.order_id,
                    agent_id=cmd.agent_id,
                    reason="invalid_or_duplicate_order",
                )
            )
            return events

        remaining = cmd.size
        opp_book = self._asks if cmd.side is Side.BUY else self._bids

        while remaining > 0 and opp_book:
            best_opp_price = min(opp_book) if cmd.side is Side.BUY else max(opp_book)
            crosses = (
                cmd.price >= best_opp_price
                if cmd.side is Side.BUY
                else cmd.price <= best_opp_price
            )
            if not crosses:
                break

            level_queue = opp_book[best_opp_price]
            while remaining > 0 and level_queue:
                resting = level_queue[0]
                if resting.agent_id == cmd.agent_id:
                    level_queue.popleft()
                    self._orders.pop(resting.order_id, None)
                    events.append(
                        CancelAckEvent(
                            seq=self._next_seq(),
                            ts=ts,
                            order_id=resting.order_id,
                            agent_id=resting.agent_id,
                            canceled_size=resting.remaining,
                        )
                    )
                    continue

                fill_qty = min(remaining, resting.remaining)
                remaining -= fill_qty
                resting.remaining -= fill_qty

                exec_id = self._next_exec_id()
                events.append(
                    TradeEvent(
                        seq=self._next_seq(),
                        ts=ts,
                        price=resting.price,
                        size=fill_qty,
                        aggressor_side=cmd.side,
                    )
                )
                events.append(
                    FillEvent(
                        seq=self._next_seq(),
                        ts=ts,
                        exec_id=f"{exec_id}-M",
                        order_id=resting.order_id,
                        agent_id=resting.agent_id,
                        side=resting.side,
                        price=resting.price,
                        size=fill_qty,
                        is_maker=True,
                        fee_ticks=fill_qty * self.maker_fee,
                    )
                )
                events.append(
                    FillEvent(
                        seq=self._next_seq(),
                        ts=ts,
                        exec_id=f"{exec_id}-T",
                        order_id=cmd.order_id,
                        agent_id=cmd.agent_id,
                        side=cmd.side,
                        price=resting.price,
                        size=fill_qty,
                        is_maker=False,
                        fee_ticks=fill_qty * self.taker_fee,
                    )
                )
                if resting.remaining == 0:
                    level_queue.popleft()
                    self._orders.pop(resting.order_id, None)

            if not level_queue:
                opp_book.pop(best_opp_price, None)

        if remaining > 0:
            order = RestingOrder(
                order_id=cmd.order_id,
                agent_id=cmd.agent_id,
                side=cmd.side,
                price=cmd.price,
                remaining=remaining,
                ts=ts,
            )
            own_book = self._bids if cmd.side is Side.BUY else self._asks
            own_book.setdefault(cmd.price, deque()).append(order)
            self._orders[cmd.order_id] = order
            events.append(
                OrderAckEvent(
                    seq=self._next_seq(),
                    ts=ts,
                    order_id=cmd.order_id,
                    agent_id=cmd.agent_id,
                    side=cmd.side,
                    price=cmd.price,
                    size=remaining,
                )
            )
        return events

    def _handle_cancel(self, cmd: OrderCommand, ts: int) -> list[MarketEvent]:
        resting = self._orders.pop(cmd.order_id, None)
        if resting is None:
            return [
                CancelAckEvent(
                    seq=self._next_seq(),
                    ts=ts,
                    order_id=cmd.order_id,
                    agent_id=cmd.agent_id,
                    canceled_size=0,
                )
            ]
        book = self._bids if resting.side is Side.BUY else self._asks
        level_queue = book.get(resting.price)
        if level_queue is not None:
            try:
                level_queue.remove(resting)
            except ValueError:
                pass
            if not level_queue:
                book.pop(resting.price, None)

        return [
            CancelAckEvent(
                seq=self._next_seq(),
                ts=ts,
                order_id=resting.order_id,
                agent_id=resting.agent_id,
                canceled_size=resting.remaining,
            )
        ]

    def snapshot(self, ts: int, depth: int = 5) -> BookSnapshot:
        bid_prices = sorted(self._bids.keys(), reverse=True)[:depth]
        ask_prices = sorted(self._asks.keys())[:depth]
        bids = tuple(
            BookLevel(price=p, size=sum(o.remaining for o in self._bids[p]))
            for p in bid_prices
        )
        asks = tuple(
            BookLevel(price=p, size=sum(o.remaining for o in self._asks[p]))
            for p in ask_prices
        )
        return BookSnapshot(seq=self._next_seq(), ts=ts, bids=bids, asks=asks)
