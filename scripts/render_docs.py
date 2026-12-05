#!/usr/bin/env python3
"""Render README, SUBMISSION, audit log and checklist from measured results.

Numbers come only from bench/bench_risk_adjusted.json and report/last_run.json.
The build aborts if a result file is missing, an audit entry cites a test that
does not exist, or SUBMISSION.md exceeds the word budget. Nothing is written
until every check has passed.

    python3 scripts/render_docs.py [--sha SHA] [--gates lint,test,fresh]
"""
import argparse
import json
import sys
from pathlib import Path
from typing import NamedTuple

NAME, ROLL, INST = "Anushka Dhiman", "23BAI10563", "VIT Bhopal University"
REPO = "https://github.com/anushkaaa26/aegis-mm-yubi"
CUTOFF = "Sunday 5:00 PM IST"
WORD_LIMIT = 780  # portal limit is 800; the margin covers counter differences
F = "`" * 3  # code fence, built here so this file survives being pasted inside a fenced block
AGENTS = ("aegis_mm", "aegis_no_tox", "aegis_no_adv", "fixed_spread")


class Entry(NamedTuple):
    stage: str
    title: str
    flaw: str
    fix: str
    evidence: str  # a test name (verified to exist) or a make target
    headline: bool = False


AUDIT = [
    Entry("design", "Markout included captured spread",
          "Markout was measured from the fill price, so widening the spread raised the markout, "
          "lowered toxicity and tightened the spread again (a feedback loop).",
          "Price-impact-only markout, max(0, -s*(mid(t+h) - mid(t))).",
          "test_entry1_widening_spread_does_not_change_toxicity_markout", True),
    Entry("design", "Over-strict shield invariant",
          "|P| + B <= cap blocked buys that reduce a short position.",
          "Directional invariants P + B <= cap and -P + S <= cap.",
          "test_entry2_buy_reducing_short_passes_shield", True),
    Entry("design", "Collinear fair-value features",
          "An AI review suggested regressing on both microprice-mid and imbalance; a cross-check showed they "
          "differ only by a spread/2 factor.",
          "Regress on [imbalance, signed_flow] only.",
          "test_entry3_fair_value_features_are_non_collinear"),
    Entry("design", "Ambiguous inventory normalization",
          "q/cap was used with an unscaled gamma that appeared in two terms.",
          "Inventory q is denominated in lots.",
          "test_entry4_inventory_skew_uses_lots_not_normalized_cap"),
    Entry("design", "Toxicity froze on a pulled side",
          "Toxicity updated only on fills, so a pulled side never saw a fill and never recovered.",
          "Per-step decay toward the prior, plus cooldown and probation states.",
          "test_entry5_toxicity_decays_with_zero_fills_and_resumes", True),
    Entry("design", "Volatility collapse on the tick grid",
          "Clipping returns purely relative to sigma let sigma collapse when most returns were zero.",
          "Clip at max(c*sigma, 1 tick) and enforce vol_min_ticks.",
          "test_entry6_volatility_does_not_collapse_on_tick_grid"),
    Entry("build", "Unused test imports",
          "Dead imports in the test suite.",
          "Removed; ruff and mypy --strict now pass.",
          "make lint"),
    Entry("build", "Taker spread-crossing and frozen-config mutation",
          "Quotes could cross the spread and take liquidity; tests mutated frozen config dataclasses.",
          "Post-only clamp in AegisStrategy.step(), tighter RLS prior bounds, dataclasses.replace in tests.",
          "make test"),
]


def load(path):
    p = Path(path)
    if not p.exists():
        sys.exit(f"missing {p}: run `make bench` and `make run` first (no placeholder numbers are written)")
    return json.loads(p.read_text(encoding="utf-8"))


def verify_audit():
    src = "\n".join(p.read_text(encoding="utf-8") for p in Path("tests").rglob("*.py"))
    missing = [e.evidence for e in AUDIT if e.evidence.startswith("test_") and f"def {e.evidence}(" not in src]
    if missing:
        sys.exit("audit log cites tests that do not exist: " + ", ".join(missing))


def table(rows):
    head = ("| Agent | Mean PnL [95% CI] | Sharpe | Max DD | Max / mean inventory | Adverse cost | Clamp % |\n"
            "|---|---:|---:|---:|---:|---:|---:|\n")
    return head + "\n".join(
        f"| {r['agent']} | {r['mean_pnl']:.1f} [{r['ci_lo']:.1f}, {r['ci_hi']:.1f}] | {r['sharpe']:.2f} "
        f"| {r['max_dd']:.1f} | {r['max_inv']} / {r['mean_inv']:.2f} | {r['adverse']:.2f} "
        f"| {100 * r['clamp_rate']:.1f} |" for r in rows)


def readme(env, lat, rows):
    docs = ["SUBMISSION.md", "docs/AI_AUDIT_LOG.md", "docs/CHECKLIST.md"]
    docs += [p for p in ("docs/DEFENSE.md", "docs/MANUAL_TESTS.md") if Path(p).exists()]
    return f"""# AEGIS-MM: an adverse-selection-aware market maker with a risk shield

**Yubi Engineering Campus Challenge · Problem 3 — Adversarial Market-Making Agent**

The strategy proposes quotes; an independent shield decides what reaches the exchange. Prices and sizes are
integer ticks and lots throughout, and every run is replayable from a hash-chained event log.

## Run

{F}bash
make run      # build the pinned image, run the offline tournament, print the leaderboard, write report/index.html
make test     # unit, invariant, Hypothesis stateful (hostile exchange) and adversarial tests
make bench    # full multi-seed evaluation -> bench/bench_risk_adjusted.json
make report   # rebuild report/index.html from report/last_run.json
make replay LOG=<file>   # replay a JSONL event log with strict schema validation
make lint     # ruff check + mypy --strict
{F}

## Architecture

{F}text
Exchange / TCP feed / Sim
  -> Adapter        sequence order, gap flag, out-of-order buffer, exec_id dedup
  -> Estimators     2x2 RLS fair value, winsorized volatility, fill intensity k, per-side adverse cost
  -> Strategy       inventory-skewed reservation price, post-only integer quotes, toxicity state machine
  -> Risk shield    headroom caps, drawdown kill switch with reduce-only unwind, rate and price-band checks
  -> Exchange / Sim + hash-chained event log
{F}

## Guarantees and what they assume

| Guarantee | Holds when |
|---|---|
| Position never exceeds the cap: `P + B <= cap` and `-P + S <= cap` hold after every action (B, S include in-flight orders and pending cancels) | The exchange never fills more than the live quantity; a position mismatch trips the kill switch |
| After a drawdown breach: cancel-all, then reduce-only unwind | A jump can overshoot the limit by about cap x jump size (measured in the stress test) |
| No quotes on bad input: NaN, crossed or locked book, stale or gapped feed | Detected by sequence, staleness and book sanity, not by the price band |
| Same log and config give the same event-log hash | Pinned container, same CPU architecture, fixed `PYTHONHASHSEED` and thread count |

## Results

Environment: {env}

Strategy + shield latency per update: {lat}

{table(rows)}

The simulator is ours: these numbers describe behaviour in that world, not live-market performance.

## Documents

""" + "\n".join(f"- [{p}]({p})" for p in docs) + f"\n\nCandidate: {NAME} · {INST} · {ROLL}\n"


def submission(env, lat, rows, sha):
    bench = "\n".join(
        f"- **{r['agent']}**: PnL {r['mean_pnl']:.1f} [{r['ci_lo']:.1f}, {r['ci_hi']:.1f}], Sharpe {r['sharpe']:.2f}, "
        f"max DD {r['max_dd']:.1f}, max/mean inventory {r['max_inv']}/{r['mean_inv']:.2f}, clamp {100 * r['clamp_rate']:.1f}%"
        for r in rows)
    audit = "\n".join(f"- **{e.title}** ({e.stage}): {e.fix} Test: `{e.evidence}`" for e in AUDIT if e.headline)
    commit = f"`{sha}` (code frozen here; the next commit only records this hash)" if sha else "pending (set by scripts/freeze.sh)"
    return f"""# Problem 3 – Adversarial Market-Making Agent (AEGIS-MM)

**Candidate:** {NAME} | **Institution / Roll:** {INST}, {ROLL}
**Repository:** {REPO}
**Target commit:** {commit}

## 1. Problem Definition
A market maker earns spread from uninformed flow but loses to informed traders and latency snipers who hit stale quotes just before the price moves. The agent must estimate fair value, skew quotes for inventory, price adverse selection per side, and obey hard limits under faulty feeds and adversarial flow.

## 2. Solution Approach and Use Case
`make run` builds the pinned image and, offline, runs AEGIS-MM against two ablations (`aegis_no_tox`, `aegis_no_adv`), a `fixed_spread` baseline and an opponent zoo (background liquidity, noise, informed, sniper, momentum, undercutter) across market regimes. It prints a bootstrapped leaderboard and writes `report/index.html`.

Trade-offs: Avellaneda–Stoikov over GLFT, because its risk terms are simple to state and bound; price-impact markouts over RL, which would overfit a simulator I wrote and cannot be bounded; stdlib plus PyYAML over NumPy, for deterministic replay and a fast build.

## 3. User Interface Design
Terminal commands (`make run|test|bench|report|replay`, `aegis tournament`) and a self-contained `report/index.html` with the leaderboard, PnL decomposition (spread capture, price impact, fees), PnL and inventory curves, and per-side toxicity states. Limits and scoring presets (`risk_adjusted`, `raw_pnl`) live in `config/default.yaml`.

## 4. System Architecture and Technical Approach
Adapter, estimators, strategy, shield, exchange, in integer ticks and lots. The adapter orders messages by sequence, flags gaps and deduplicates by `exec_id`.
- Fair value: `m_hat = mid + beta·[imbalance, signed_flow]`, a 2x2 RLS with forgetting and clamps.
- Reservation price: `r = m_hat − q·gamma·sigma²·tau` (q in lots, tau a fixed risk horizon).
- Half-spread: `max(delta_min, ½·gamma·sigma²·tau + (1/gamma)·ln(1 + gamma/k) + fee_net + L_side)`; bid floored, ask ceiled, both post-only.
- Adverse cost `L_side`: EWMA of `max(0, −s·(mid(t+h) − mid(t)))`. Price impact, not fill price, stops spread capture hiding toxic flow.
- Volatility: winsorized EWMA with a one-tick floor; jumps trigger a cooldown.
- Toxicity: per side NORMAL → PULLED → PROBATION → NORMAL, decaying each step so a pulled side recovers without fills.
- Determinism: isolated per-component RNG streams and a hash-chained SHA-256 event log.

## 5. Invariants, Concurrency and Edge Conditions
The shield approves an order only if `P + B ≤ cap` and `−P + S ≤ cap` still hold, where B and S count live, in-flight and pending-cancel quantity. Fills move quantity from B to P and cancels only lower B, so the invariants hold by induction and |P| ≤ cap, assuming the exchange never over-fills. Also enforced: reduce-only unwind after a drawdown kill, cancel-all on NaN, crossed or locked, stale or gapped feeds, fill deduplication, exact accounting (`cash + P·mark = PnL`), replay-hash determinism and price-shift equivariance. Tested with unit, Hypothesis stateful hostile-exchange, TCP mock and overshoot tests. A jump can overshoot the drawdown limit by about cap × jump size.

## 6. Empirical Benchmarks and Performance
Environment: {env}
{bench}
Latency per update: {lat}. The simulator is my own, so results describe behaviour in that world, not live-market performance.

## 7. Trade-Off Analysis and Scalability Limits
I prioritized determinism, bounded risk and low drawdown over aggressive quoting. At 10x message rate the bottlenecks are JSON parsing, per-step estimator updates and re-quoting on every message. Remedies: batch events, skip unchanged top-of-book quotes, use `orjson` or compiled hot paths.

## 8. AI Assistance Audit Log
Tools: Claude and Gemini (architecture review, code and test drafting, debugging). Full log: `docs/AI_AUDIT_LOG.md`.
{audit}
"""


def audit_log():
    out = [f"# AI Assistance Audit Log\n\nCandidate: {NAME} | {INST} | {ROLL}\n",
           "Tools: Claude and Gemini — architecture review, edge-case critique, code and test scaffolding, debugging.\n",
           "Each entry names the evidence guarding against a regression. Test names are checked against "
           "`tests/` when this file is generated.\n"]
    for stage in ("design", "build"):
        out.append(f"## {stage.title()} stage\n")
        for n, e in enumerate(AUDIT, 1):
            if e.stage == stage:
                out.append(f"### {n}. {e.title}\n- **Flaw:** {e.flaw}\n- **Fix:** {e.fix}\n- **Evidence:** `{e.evidence}`\n")
    return "\n".join(out)


def checklist(sha, gates, wc):
    items = [
        (True, f"Candidate: {NAME} | {INST} | {ROLL}"),
        (True, "Problem 3 – Adversarial Market-Making Agent"),
        (True, f"Repository: {REPO}"),
        (True, f"SUBMISSION.md is {wc} words (limit 800)"),
        (True, "Every audit entry cites a test that exists"),
        ("lint" in gates, "`make lint` passes (ruff, mypy --strict)"),
        ("test" in gates, "`make test` passes"),
        ("fresh" in gates, "`make run` passes from a fresh clone, offline"),
        (bool(sha), f"Target commit recorded: {sha or 'pending'}"),
        (False, f"Nothing pushed after {CUTOFF} (check manually)"),
    ]
    return "# Submission Checklist\n\n" + "\n".join(f"- [{'x' if ok else ' '}] {t}" for ok, t in items) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", default="", help="frozen target commit to record")
    ap.add_argument("--gates", default="", help="comma list of gates that passed: lint,test,fresh")
    args = ap.parse_args()

    bench, run = load("bench/bench_risk_adjusted.json"), load("report/last_run.json")
    by_agent = {r["agent"]: r for r in bench["leaderboard"]}
    absent = [a for a in AGENTS if a not in by_agent]
    if absent:
        sys.exit(f"bench file has no rows for: {', '.join(absent)}")
    rows = [by_agent[a] for a in AGENTS]
    env = (f"Python {bench['python']} ({bench['machine']}), {len(bench['seeds'])} seeds x {len(bench['regimes'])} regimes, "
           f"{bench['steps_per_episode']} steps/episode, config hash `{bench['config_hash']}`; "
           f"`make bench` {bench['elapsed_s']}s, `make run` {run['elapsed_s']}s.")
    lat = " / ".join(f"p{q} {bench[f'latency_p{q}_us']:.1f} us" for q in (50, 95, 99))

    verify_audit()
    sub = submission(env, lat, rows, args.sha)
    wc = len(sub.split())
    if wc > WORD_LIMIT:
        sys.exit(f"SUBMISSION.md is {wc} words; budget is {WORD_LIMIT}")

    files = {"README.md": readme(env, lat, rows), "SUBMISSION.md": sub,
             "docs/AI_AUDIT_LOG.md": audit_log(),
             "docs/CHECKLIST.md": checklist(args.sha, set(args.gates.split(",")), wc)}
    for path, text in files.items():
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(f"wrote {', '.join(files)} (SUBMISSION.md: {wc}/{WORD_LIMIT} words)")


if __name__ == "__main__":
    main()
