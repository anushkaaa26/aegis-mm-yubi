# Problem 3 – Adversarial Market-Making Agent (AEGIS-MM)

**Candidate:** Anushka Dhiman | **Institution / Roll:** VIT Bhopal University, 23BAI10563
**Repository:** https://github.com/anushkaaa26/aegis-mm-yubi
**Target commit:** `671e541493e82b85e70856ff0aca1f33269a2a1b` (code frozen here; the next commit only records this hash)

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
Environment: Python 3.12.7 (aarch64), 10 seeds x 4 regimes, 2000 steps/episode, config hash `b9d530ec234d`; `make bench` 94.55s, `make run` 8.33s.
- **aegis_mm**: PnL -156.4 [-235.4, -73.2], Sharpe -0.36, max DD 793.9, max/mean inventory 20/5.14, clamp 11.0%
- **aegis_no_tox**: PnL 401.3 [204.8, 584.1], Sharpe 0.96, max DD 759.7, max/mean inventory 20/4.84, clamp 3.4%
- **aegis_no_adv**: PnL 107.5 [-68.9, 294.5], Sharpe 0.06, max DD 926.0, max/mean inventory 20/5.43, clamp 12.0%
- **fixed_spread**: PnL 666.4 [373.4, 1015.2], Sharpe 1.67, max DD 820.1, max/mean inventory 20/5.83, clamp 5.4%
Latency per update: p50 14.3 us / p95 28.0 us / p99 35.0 us. The simulator is my own, so results describe behaviour in that world, not live-market performance.

## 7. Trade-Off Analysis and Scalability Limits
I prioritized determinism, bounded risk and low drawdown over aggressive quoting. At 10x message rate the bottlenecks are JSON parsing, per-step estimator updates and re-quoting on every message. Remedies: batch events, skip unchanged top-of-book quotes, use `orjson` or compiled hot paths.

## 8. AI Assistance Audit Log
Tools: Claude and Gemini (architecture review, code and test drafting, debugging). Full log: `docs/AI_AUDIT_LOG.md`.
- **Markout included captured spread** (design): Price-impact-only markout, max(0, -s*(mid(t+h) - mid(t))). Test: `test_entry1_widening_spread_does_not_change_toxicity_markout`
- **Over-strict shield invariant** (design): Directional invariants P + B <= cap and -P + S <= cap. Test: `test_entry2_buy_reducing_short_passes_shield`
- **Toxicity froze on a pulled side** (design): Per-step decay toward the prior, plus cooldown and probation states. Test: `test_entry5_toxicity_decays_with_zero_fills_and_resumes`
