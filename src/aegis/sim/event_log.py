from __future__ import annotations

import dataclasses
import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Any

from aegis.types import MarketEvent


def _serialize(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        out = {"__type__": type(obj).__name__}
        for f in dataclasses.fields(obj):
            out[f.name] = _serialize(getattr(obj, f.name))
        return out
    if isinstance(obj, (list, tuple)):
        return [_serialize(x) for x in obj]
    return obj


class HashChainedEventLog:
    """Append-only event log with SHA-256 hash chaining."""

    def __init__(self) -> None:
        self._head_hash: str = "0" * 64
        self._records: list[dict[str, Any]] = []

    @property
    def digest(self) -> str:
        return self._head_hash

    def __len__(self) -> int:
        return len(self._records)

    def append(self, event: MarketEvent) -> str:
        payload = _serialize(event)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        new_hash = hashlib.sha256(
            f"{self._head_hash}:{canonical}".encode("utf-8")
        ).hexdigest()
        self._head_hash = new_hash
        self._records.append({"hash": new_hash, "event": payload})
        return new_hash

    def write_jsonl(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as fh:
            for rec in self._records:
                fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
