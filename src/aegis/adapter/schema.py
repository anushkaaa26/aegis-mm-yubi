from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aegis.types import (
    BookLevel,
    BookSnapshot,
    CancelAckEvent,
    FillEvent,
    MarketEvent,
    OrderAckEvent,
    RejectEvent,
    Side,
    TradeEvent,
)


class SchemaValidationError(ValueError):
    """Raised when a supplied event log record violates the schema."""


def _req(obj: dict[str, Any], key: str, expected_type: type[Any]) -> Any:
    if key not in obj:
        raise SchemaValidationError(f"Missing required field '{key}'")
    val = obj[key]
    if expected_type is float and isinstance(val, (int, float)):
        return float(val)
    if not isinstance(val, expected_type):
        raise SchemaValidationError(
            f"Field '{key}' expected {expected_type.__name__}, got {type(val).__name__}"
        )
    return val


def parse_event_dict(raw: dict[str, Any]) -> MarketEvent:
    payload = raw.get("event", raw)
    if not isinstance(payload, dict):
        raise SchemaValidationError("Event record must be a JSON object")

    etype = _req(payload, "__type__", str)
    seq = _req(payload, "seq", int)
    ts = _req(payload, "ts", int)

    if etype == "BookSnapshot":
        bids = tuple(
            BookLevel(price=_req(lv, "price", int), size=_req(lv, "size", int))
            for lv in _req(payload, "bids", list)
        )
        asks = tuple(
            BookLevel(price=_req(lv, "price", int), size=_req(lv, "size", int))
            for lv in _req(payload, "asks", list)
        )
        return BookSnapshot(seq=seq, ts=ts, bids=bids, asks=asks)

    if etype == "TradeEvent":
        return TradeEvent(
            seq=seq,
            ts=ts,
            price=_req(payload, "price", int),
            size=_req(payload, "size", int),
            aggressor_side=Side(_req(payload, "aggressor_side", str)),
        )

    if etype == "FillEvent":
        return FillEvent(
            seq=seq,
            ts=ts,
            exec_id=_req(payload, "exec_id", str),
            order_id=_req(payload, "order_id", str),
            agent_id=_req(payload, "agent_id", str),
            side=Side(_req(payload, "side", str)),
            price=_req(payload, "price", int),
            size=_req(payload, "size", int),
            is_maker=_req(payload, "is_maker", bool),
            fee_ticks=_req(payload, "fee_ticks", float),
        )

    if etype == "OrderAckEvent":
        return OrderAckEvent(
            seq=seq,
            ts=ts,
            order_id=_req(payload, "order_id", str),
            agent_id=_req(payload, "agent_id", str),
            side=Side(_req(payload, "side", str)),
            price=_req(payload, "price", int),
            size=_req(payload, "size", int),
        )

    if etype == "CancelAckEvent":
        return CancelAckEvent(
            seq=seq,
            ts=ts,
            order_id=_req(payload, "order_id", str),
            agent_id=_req(payload, "agent_id", str),
            canceled_size=_req(payload, "canceled_size", int),
        )

    if etype == "RejectEvent":
        return RejectEvent(
            seq=seq,
            ts=ts,
            order_id=_req(payload, "order_id", str),
            agent_id=_req(payload, "agent_id", str),
            reason=_req(payload, "reason", str),
        )

    raise SchemaValidationError(f"Unsupported event type '{etype}'")


def load_jsonl_events(path: str | Path) -> list[MarketEvent]:
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Event log not found: {target}")
    events: list[MarketEvent] = []
    with target.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                raw = json.loads(stripped)
                events.append(parse_event_dict(raw))
            except Exception as exc:
                raise SchemaValidationError(f"Line {line_no}: {exc}") from exc
    return events
