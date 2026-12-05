from __future__ import annotations

import json
import socket

from aegis.adapter.mock_server import MockExchangeTCPServer
from aegis.adapter.schema import parse_event_dict
from aegis.adapter.tournament import TournamentAdapter
from aegis.config import load_config
from aegis.eval.runner import run_episode, run_head_to_head
from aegis.types import BookLevel, BookSnapshot


def test_out_of_order_packets_reassemble_and_recover() -> None:
    adapter = TournamentAdapter(max_reorder_buffer=8)
    b1 = BookSnapshot(seq=1, ts=1, bids=(BookLevel(9999, 10),), asks=(BookLevel(10001, 10),))
    b2 = BookSnapshot(seq=2, ts=2, bids=(BookLevel(10000, 10),), asks=(BookLevel(10002, 10),))
    b3 = BookSnapshot(seq=3, ts=3, bids=(BookLevel(10001, 10),), asks=(BookLevel(10003, 10),))

    assert [e.seq for e in adapter.ingest(b1)] == [1]
    # Deliver seq 3 before seq 2 -> buffered
    assert adapter.ingest(b3) == []
    assert adapter.gap_detected is False

    # Deliver seq 2 -> flushes 2 and 3 in order
    ordered = adapter.ingest(b2)
    assert [e.seq for e in ordered] == [2, 3]
    assert adapter.last_book is not None and adapter.last_book.seq == 3


def test_out_of_model_storm_regime_preserves_invariants() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    res = run_episode(cfg, "aegis_mm", "out_of_model_storm", seed=303, steps=300)
    assert res.max_abs_inv <= cfg.risk.position_cap_lots
    assert len(res.event_log_hash) == 64


def test_head_to_head_tournament_completes() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    out = run_head_to_head(
        cfg, ("aegis_mm", "aegis_no_tox", "fixed_spread"), "sniper_jump", seed=101, steps=150
    )
    assert set(out.keys()) == {"aegis_mm", "aegis_no_tox", "fixed_spread"}
    for ep in out.values():
        assert ep.max_abs_inv <= cfg.risk.position_cap_lots


def test_tcp_mock_server_streams_valid_events() -> None:
    events = [
        BookSnapshot(seq=1, ts=1, bids=(BookLevel(9999, 8),), asks=(BookLevel(10001, 8),)),
        BookSnapshot(seq=2, ts=2, bids=(BookLevel(10000, 8),), asks=(BookLevel(10002, 8),)),
    ]
    srv = MockExchangeTCPServer(events)
    srv.start()
    try:
        with socket.create_connection((srv.host, srv.port), timeout=2.0) as s:
            s.settimeout(2.0)
            raw = b""
            while b'{"__type__":"EOF"}' not in raw:
                chunk = s.recv(4096)
                if not chunk:
                    break
                raw += chunk
    finally:
        srv.stop()

    parsed = []
    for line in raw.decode("utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            if obj.get("__type__") != "EOF":
                parsed.append(parse_event_dict(obj))
    assert len(parsed) == 2
