# AEGIS-MM: an adverse-selection-aware market maker with a risk shield

**Yubi Engineering Campus Challenge · Problem 3 — Adversarial Market-Making Agent**

The strategy proposes quotes; an independent shield decides what reaches the exchange. Prices and sizes are
integer ticks and lots throughout, and every run is replayable from a hash-chained event log.

## Run

```bash
make run      # build the pinned image, run the offline tournament, print the leaderboard, write report/index.html
make test     # unit, invariant, Hypothesis stateful (hostile exchange) and adversarial tests
make bench    # full multi-seed evaluation -> bench/bench_risk_adjusted.json
make report   # rebuild report/index.html from report/last_run.json
make replay LOG=<file>   # replay a JSONL event log with strict schema validation
make lint     # ruff check + mypy --strict
```

## Architecture

```text
Exchange / TCP feed / Sim
  -> Adapter        sequence order, gap flag, out-of-order buffer, exec_id dedup
  -> Estimators     2x2 RLS fair value, winsorized volatility, fill intensity k, per-side adverse cost
  -> Strategy       inventory-skewed reservation price, post-only integer quotes, toxicity state machine
  -> Risk shield    headroom caps, drawdown kill switch with reduce-only unwind, rate and price-band checks
  -> Exchange / Sim + hash-chained event log
```

## Guarantees and what they assume

| Guarantee | Holds when |
|---|---|
| Position never exceeds the cap: `P + B <= cap` and `-P + S <= cap` hold after every action (B, S include in-flight orders and pending cancels) | The exchange never fills more than the live quantity; a position mismatch trips the kill switch |
| After a drawdown breach: cancel-all, then reduce-only unwind | A jump can overshoot the limit by about cap x jump size (measured in the stress test) |
| No quotes on bad input: NaN, crossed or locked book, stale or gapped feed | Detected by sequence, staleness and book sanity, not by the price band |
| Same log and config give the same event-log hash | Pinned container, same CPU architecture, fixed `PYTHONHASHSEED` and thread count |

## Results

Environment: Python 3.12.7 (aarch64), 10 seeds x 4 regimes, 2000 steps/episode, config hash `b9d530ec234d`; `make bench` 94.55s, `make run` 8.33s.

Strategy + shield latency per update: p50 14.3 us / p95 28.0 us / p99 35.0 us

| Agent | Mean PnL [95% CI] | Sharpe | Max DD | Max / mean inventory | Adverse cost | Clamp % |
|---|---:|---:|---:|---:|---:|---:|
| aegis_mm | -156.4 [-235.4, -73.2] | -0.36 | 793.9 | 20 / 5.14 | 2.83 | 11.0 |
| aegis_no_tox | 401.3 [204.8, 584.1] | 0.96 | 759.7 | 20 / 4.84 | 3.14 | 3.4 |
| aegis_no_adv | 107.5 [-68.9, 294.5] | 0.06 | 926.0 | 20 / 5.43 | 2.55 | 12.0 |
| fixed_spread | 666.4 [373.4, 1015.2] | 1.67 | 820.1 | 20 / 5.83 | 2.65 | 5.4 |

The simulator is ours: these numbers describe behaviour in that world, not live-market performance.

## Documents

- [SUBMISSION.md](SUBMISSION.md)
- [docs/AI_AUDIT_LOG.md](docs/AI_AUDIT_LOG.md)
- [docs/CHECKLIST.md](docs/CHECKLIST.md)
- [docs/DEFENSE.md](docs/DEFENSE.md)
- [docs/MANUAL_TESTS.md](docs/MANUAL_TESTS.md)

Candidate: Anushka Dhiman · VIT Bhopal University · 23BAI10563
