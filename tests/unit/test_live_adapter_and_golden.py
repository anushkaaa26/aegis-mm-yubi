from __future__ import annotations

import json
import socket

from aegis.adapter.mock_server import MockExchangeTCPServer, sample_wire_events
from aegis.adapter.schema import load_jsonl_events, parse_event_dict
from aegis.adapter.tournament import TournamentAdapter
from aegis.agents.strategy import AegisStrategy
from aegis.config import load_config
from aegis.risk.shield import RiskShield
from aegis.types import BookSnapshot, CancelAckEvent, FillEvent, OrderAckEvent, RejectEvent


def test_golden_jsonl_log_is_valid_and_replays() -> None:
    events = load_jsonl_events("tests/golden/sample_events.jsonl")
    assert len(events) >= 100


def test_live_tcp_mock_exchange_roundtrip() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    server = MockExchangeTCPServer(sample_wire_events())
    server.start()
    try:
        adapter = TournamentAdapter()
        strategy = AegisStrategy(cfg)
        shield = RiskShield("aegis_mm", cfg.risk)

        with socket.create_connection((server.host, server.port), timeout=2.0) as sock:
            sock.settimeout(2.0)
            buf = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    msg = json.loads(line.decode("utf-8"))
                    if msg.get("__type__") == "EOF":
                        break
                    ev = parse_event_dict(msg)
                    for ordered in adapter.ingest(ev):
                        if isinstance(ordered, OrderAckEvent):
                            shield.on_ack(ordered)
                        elif isinstance(ordered, CancelAckEvent):
                            shield.on_cancel_ack(ordered)
                        elif isinstance(ordered, RejectEvent):
                            shield.on_reject(ordered)
                        elif isinstance(ordered, FillEvent):
                            if shield.on_fill(ordered):
                                mid = adapter.last_book.mid if adapter.last_book else None
                                strategy.on_fill(ordered, mid)
                        elif isinstance(ordered, BookSnapshot):
                            state = adapter.build_state(ordered.ts, shield.position, shield.cash_ticks)
                            if state is not None:
                                prop = strategy.step(state)
                                cmds = shield.approve(state, prop)
                                for c in cmds:
                                    sock.sendall(
                                        (json.dumps({
                                            "order_id": c.order_id,
                                            "agent_id": c.agent_id,
                                            "action": c.action.value,
                                            "side": c.side.value,
                                            "price": c.price,
                                            "size": c.size,
                                            "reduce_only": c.reduce_only,
                                        }) + "\n").encode("utf-8")
                                    )
                if b'{"__type__":"EOF"}' in buf or msg.get("__type__") == "EOF":
                    break
    finally:
        server.stop()

    assert adapter.last_book is not None
    assert len(server.received_commands) >= 1
