# Defense Prep Sheet

Rehearse every "live change" below once before the session and note what actually happens. Where this sheet says "check", it is something to confirm against your own run, not a claim.

## 1. Derivations (one breath each)

**Fair value.** `m_hat = mid + beta·[imbalance, signed_flow]`, fitted by RLS with forgetting, clamped, falling back to mid. Microprice is not added as a feature: `microprice − mid = (spread/2)·imbalance`, so it is collinear with imbalance.

**Avellaneda–Stoikov.** Maximize exponential utility of terminal wealth with fills at rate `λ(δ) = A·e^(−kδ)`. The HJB equation, expanded to second order in inventory q, gives:
- Reservation price `r = m_hat − q·γ·σ²·τ`. Inventory shifts both quotes away from the side you are loaded on.
- Half-spread `½·γ·σ²·τ + (1/γ)·ln(1 + γ/k)`. As γ → 0 the second term tends to `1/k`, the risk-neutral optimum.

Here `τ` is a fixed risk horizon from config, not time-to-close. It plays the role GLFT's stationary skew plays, without being derived.

**Fee term.** Per-fill cost `c` changes the objective to `A·e^(−kδ)·(δ − c)`. Setting the derivative to zero gives `δ* = c + 1/k`, so `fee_net` adds to the half-spread. A rebate makes `c` negative, which is why `delta_min` floors the result.

**Adverse selection.** `L_side = EWMA(max(0, −s·(mid(t+h) − mid(t))))`, with `s = +1` when our bid was hit. It uses mid-to-mid impact, not fill price. Fill-price markout includes the half-spread we captured, so widening raises it, which lowers toxicity, which tightens the spread: a feedback loop.

**Honest caveat.** The A-S term, fee term and adverse-selection term are each derivable. Their sum is an engineering composition, not a joint optimum.

**Why A-S over GLFT.** GLFT drops the `(T − t)` factor and encodes hard inventory bounds, but its closed form depends on the noisy estimates of A and k. The shield already provides the hard bound, so I kept the simpler model.

## 2. Shield invariant, by induction

State: P position, B live buy quantity, S live sell quantity. B and S include in-flight orders and pending cancels. Invariant: `P + B ≤ cap` and `−P + S ≤ cap`.
- **Base:** P = B = S = 0.
- **Place a buy of size n:** allowed only if `P + B + n ≤ cap`. Sells are symmetric.
- **Fill of size f ≤ live quantity:** B drops by f, P rises by f, so `P + B` is unchanged.
- **Cancel ack:** B only decreases.
- **Late fill reports:** B has not dropped yet, so the ledger stays conservative.

Since B, S ≥ 0: `P ≤ cap − B ≤ cap` and `−P ≤ cap − S ≤ cap`, hence `|P| ≤ cap`.

**Why not `|P| + B ≤ cap`.** It blocks risk-reducing orders. With P = −8 and cap = 10, a buy of 5 gives `|P| + B = 13` and is rejected, though `P + B = −3` is safe.

**Assumption to state first:** the exchange never fills more than the live quantity. A position mismatch against the exchange report trips the kill switch.

## 3. Live-change answers

| They say | You do | Say |
|---|---|---|
| Position limit halved | Edit the cap in `config/default.yaml`, re-run | The shield enforces it with no code change; clamp % rises. Check what happens to inventory already above the new cap. |
| Fee or rebate changed | Edit the fee setting, re-run | It enters as `fee_net` in the half-spread; `delta_min` floors it. |
| Tick size changed | Edit the tick size | Quotes are floored (bid) and ceiled (ask) on an integer grid. Check `delta_min` and the volatility floor, both in ticks. |
| Informed-heavy opponent | Open the report's toxicity timeline | Per-side state goes NORMAL → PULLED → PROBATION; spread widens on the hit side only. |
| Switch scoring rule | Pick the `raw_pnl` or `risk_adjusted` preset | Different γ and caps; same code. |

## 4. Curveballs

- **Why not RL?** It would overfit a simulator I wrote, it cannot be bounded or derived live, and the shield would clamp it anyway. Price-impact markouts are interpretable and testable.
- **Is it overfit?** Parameters are tuned on train seeds only, and held-out seeds are reported separately. But the simulator is mine, so this is a weak check, and I say so.
- **What breaks at 10× message rate?** JSON parsing, per-step estimator updates and re-quoting on every message. Remedies: batch events, skip unchanged top-of-book quotes, `orjson` or a compiled hot path. A faster matching core would not help in the tournament, because their exchange does the matching.
- **Is `make run` deterministic?** The event-log hash is identical for the same log and config inside the pinned container on the same architecture, with `PYTHONHASHSEED` and thread count fixed. Elsewhere, results agree within tolerance.

## 5. Limits to volunteer before they ask

- A jump can overshoot the drawdown limit by about cap × jump size. The shield bounds further loss after the trigger; it does not prevent the gap.
- Reference-price and feed checks share the same feed, so a corrupted-but-consistent feed is not caught by the band.
- Cancel-on-disconnect depends on the exchange supporting it; your cancel-all cannot run if your process or connection dies.
- One simulator world. A second, differently built world (Hawkes arrivals, heavy-tailed sizes) would test the design out of model.
