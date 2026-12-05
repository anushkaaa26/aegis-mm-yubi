from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> int:
        return 1 if self is Side.BUY else -1

    @property
    def opposite(self) -> Side:
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderAction(str, Enum):
    NEW = "NEW"
    CANCEL = "CANCEL"


class ToxicityState(str, Enum):
    NORMAL = "NORMAL"
    PULLED = "PULLED"
    PROBATION = "PROBATION"


@dataclass(frozen=True, slots=True)
class BookLevel:
    price: int
    size: int


@dataclass(frozen=True, slots=True)
class BookSnapshot:
    seq: int
    ts: int
    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]

    @property
    def best_bid(self) -> int | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> int | None:
        return self.asks[0].price if self.asks else None

    @property
    def bid_size(self) -> int:
        return self.bids[0].size if self.bids else 0

    @property
    def ask_size(self) -> int:
        return self.asks[0].size if self.asks else 0

    @property
    def is_crossed_or_locked(self) -> bool:
        if self.best_bid is None or self.best_ask is None:
            return True
        return self.best_bid >= self.best_ask

    @property
    def mid(self) -> float | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return 0.5 * (self.best_bid + self.best_ask)


@dataclass(frozen=True, slots=True)
class TradeEvent:
    seq: int
    ts: int
    price: int
    size: int
    aggressor_side: Side


@dataclass(frozen=True, slots=True)
class FillEvent:
    seq: int
    ts: int
    exec_id: str
    order_id: str
    agent_id: str
    side: Side
    price: int
    size: int
    is_maker: bool
    fee_ticks: float


@dataclass(frozen=True, slots=True)
class OrderAckEvent:
    seq: int
    ts: int
    order_id: str
    agent_id: str
    side: Side
    price: int
    size: int


@dataclass(frozen=True, slots=True)
class CancelAckEvent:
    seq: int
    ts: int
    order_id: str
    agent_id: str
    canceled_size: int


@dataclass(frozen=True, slots=True)
class RejectEvent:
    seq: int
    ts: int
    order_id: str
    agent_id: str
    reason: str


MarketEvent = (
    BookSnapshot
    | TradeEvent
    | FillEvent
    | OrderAckEvent
    | CancelAckEvent
    | RejectEvent
)


@dataclass(frozen=True, slots=True)
class OrderCommand:
    order_id: str
    agent_id: str
    action: OrderAction
    side: Side
    price: int = 0
    size: int = 0
    reduce_only: bool = False


@dataclass(frozen=True, slots=True)
class ProposedQuotes:
    bid_price: int | None
    bid_size: int
    ask_price: int | None
    ask_size: int
    cancel_all: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class MarketState:
    ts: int
    seq: int
    book: BookSnapshot
    position: int
    cash_ticks: float
    last_book_ts: int
    feed_healthy: bool = True
    recent_trades: tuple[TradeEvent, ...] = field(default_factory=tuple)
