from __future__ import annotations

import json
import socket
import threading
from dataclasses import asdict
from enum import Enum
from typing import Any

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


def _to_wire(ev: MarketEvent) -> dict[str, Any]:
    d = asdict(ev)
    d["__type__"] = type(ev).__name__
    for k, v in list(d.items()):
        if isinstance(v, Enum):
            d[k] = v.value
    return d


def _from_wire_cmd(raw: dict[str, Any]) -> OrderCommand:
    return OrderCommand(
        order_id=str(raw["order_id"]),
        agent_id=str(raw["agent_id"]),
        action=OrderAction(str(raw["action"])),
        side=Side(str(raw["side"])),
        price=int(raw.get("price", 0)),
        size=int(raw.get("size", 0)),
        reduce_only=bool(raw.get("reduce_only", False)),
    )


class MockExchangeTCPServer:
    """Local TCP JSONL mock exchange server for live-wire adapter testing."""

    def __init__(self, events: list[MarketEvent], host: str = "127.0.0.1", port: int = 0) -> None:
        self.events = events
        self.host = host
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen(1)
        self._sock.settimeout(0.2)
        self.port: int = self._sock.getsockname()[1]
        self.received_commands: list[OrderCommand] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(0.2)
                for idx, ev in enumerate(self.events):
                    if self._stop.is_set():
                        break
                    line = (json.dumps(_to_wire(ev), sort_keys=True) + "\n").encode("utf-8")
                    try:
                        conn.sendall(line)
                    except OSError:
                        break
                    # Periodically read any command sent back by the client
                    try:
                        data = conn.recv(4096)
                        if data:
                            for raw_line in data.decode("utf-8").splitlines():
                                if raw_line.strip():
                                    self.received_commands.append(
                                        _from_wire_cmd(json.loads(raw_line))
                                    )
                    except TimeoutError:
                        pass
                    if idx == len(self.events) - 1:
                        try:
                            conn.sendall(b'{"__type__":"EOF"}\n')
                        except OSError:
                            pass


def sample_wire_events() -> list[MarketEvent]:
    return [
        BookSnapshot(seq=1, ts=1, bids=(BookLevel(9999, 10),), asks=(BookLevel(10001, 10),)),
        TradeEvent(seq=2, ts=1, price=10000, size=2, aggressor_side=Side.BUY),
        OrderAckEvent(seq=3, ts=2, order_id="aegis_mm-ord-0000001", agent_id="aegis_mm", side=Side.BUY, price=9999, size=2),
        FillEvent(seq=4, ts=3, exec_id="exec-001", order_id="aegis_mm-ord-0000001", agent_id="aegis_mm", side=Side.BUY, price=9999, size=2, is_maker=True, fee_ticks=-0.04),
        CancelAckEvent(seq=5, ts=4, order_id="aegis_mm-ord-0000002", agent_id="aegis_mm", canceled_size=2),
        RejectEvent(seq=6, ts=5, order_id="bad-ord", agent_id="aegis_mm", reason="rate_limit"),
    ]
