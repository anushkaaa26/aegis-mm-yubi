from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    required = [
        Path("Makefile"),
        Path("Dockerfile"),
        Path("pyproject.toml"),
        Path("uv.lock"),
        Path("config/default.yaml"),
        Path("src/aegis/adapter/live_client.py"),
        Path("tests/adversarial/test_evaluator_matrix.py"),
        Path("tests/golden/sample_events.jsonl"),
        Path("docs/CHECKLIST.md"),
        Path("docs/MANUAL_TESTS.md"),
    ]
    missing = [str(p) for p in required if not p.exists() or p.stat().st_size == 0]
    if missing:
        print(f"Missing or empty required artifacts: {missing}", file=sys.stderr)
        return 1

    sub_path = Path("SUBMISSION.md")
    if sub_path.exists():
        wc = len(sub_path.read_text(encoding="utf-8").split())
        print(f"SUBMISSION.md word count: {wc} / 800")
        if wc >= 800:
            print("ERROR: SUBMISSION.md exceeds 800-word limit", file=sys.stderr)
            return 1

    for cmd in (["make", "test"], ["make", "lint"]):
        proc = subprocess.run(cmd, check=False)
        if proc.returncode != 0:
            return proc.returncode

    print("Self-audit passed: all artifacts, word budget, tests, and linters are green.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
