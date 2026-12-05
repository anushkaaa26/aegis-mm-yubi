from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass

from aegis.adapter.schema import parse_event_dict
from aegis.adapter.tournament import TournamentAdapter
from aegis.agents.strategy import AegisStrategy
from aegis.config import AegisConfig
from aegis.risk.shield import RiskShield
from aegis.types import (
    BookSnapshot,
    CancelAckEvent,
    FillEvent,
    OrderAckEvent,
    OrderCommand,
    RejectEvent,
)


@dataclass(slots=True)
class LiveSessionSummary:
    events_ingested: int
    commands_sent: int
    final_position: int
    final_pnl: float
    kill_triggered: bool
    gap_detected: bool


def _encode_command(cmd: OrderCommand) -> bytes:
    payload = {
        "order_id": cmd.order_id,
        "agent_id": cmd.agent_id,
        "action": cmd.action.value,
        "side": cmd.side.value,
        "price": cmd.price,
        "size": cmd.size,
        "reduce_only": cmd.reduce_only,
    }
    return (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def run_tcp_session(
    host: str,
    port: int,
    config: AegisConfig,
    agent_id: str = "aegis_mm",
    timeout_s: float = 3.0,
    max_retries: int = 2,
    backoff_s: float = 0.05,
) -> LiveSessionSummary:
    """Connect to a newline-delimited JSON exchange feed with bounded retry & backoff."""
    adapter = TournamentAdapter()
    strategy = AegisStrategy(config)
    shield = RiskShield(agent_id=agent_id, config=config.risk)

    events_ingested = 0
    commands_sent = 0
    last_err: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            buf = b""
            with socket.create_connection((host, port), timeout=timeout_s) as sock:
                sock.settimeout(timeout_s)
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    done = False
                    while b"\n" in buf:
                        raw_line, buf = buf.split(b"\n", 1)
                        text = raw_line.decode("utf-8").strip()
                        if not text:
                            continue
                        msg = json.loads(text)
                        if msg.get("__type__") == "EOF":
                            done = True
                            break
                        ev = parse_event_dict(msg)
                        events_ingested += 1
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
                                state = adapter.build_state(
                                    ordered.ts, shield.position, shield.cash_ticks
                                )
                                if state is not None:
                                    prop = strategy.step(state)
                                    cmds = shield.approve(state, prop)
                                    for cmd in cmds:
                                        sock.sendall(_encode_command(cmd))
                                        commands_sent += 1
                    if done:
                        break
            last_err = None
            break
        except OSError as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(backoff_s * (2**attempt))

    if last_err is not None and events_ingested == 0:
        raise last_err

    mark = adapter.last_book.mid if (adapter.last_book and adapter.last_book.mid) else 0.0
    return LiveSessionSummary(
        events_ingested=events_ingested,
        commands_sent=commands_sent,
        final_position=shield.position,
        final_pnl=shield.mark_to_market_pnl(mark),
        kill_triggered=shield.kill_switch_active,
        gap_detected=adapter.gap_detected,
    )
