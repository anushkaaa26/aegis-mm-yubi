# Manual & Automated Verification Playbook

## Automated Checks
```bash
python3 scripts/self_audit.py
make test
make lint
make run
make bench
make replay LOG=tests/golden/sample_events.jsonl
Manual Checks for Live Defense
Offline Container Build & Tournament (make run): Verify Docker runs with --network none, prints the leaderboard, and writes report/index.html with inline SVG charts.

Golden Log Replay (make replay): Replay tests/golden/sample_events.jsonl and check event count, final position, and PnL.

Live Constraint Override: Edit position_cap_lots or max_drawdown_ticks in config/default.yaml, re-run make run, and confirm Max/Mean |Q| and kill-switch behavior reflect the new limit immediately.

Commit Freeze Before Cutoff: Confirm git rev-parse HEAD matches the SHA in SUBMISSION.md and docs/CHECKLIST.md, pushed before Sunday, 5:00 PM IST, with zero commits after cutoff.
