# AI Assistance Audit Log

Candidate: Anushka Dhiman | VIT Bhopal University | 23BAI10563

Tools: Claude and Gemini — architecture review, edge-case critique, code and test scaffolding, debugging.

Each entry names the evidence guarding against a regression. Test names are checked against `tests/` when this file is generated.

## Design stage

### 1. Markout included captured spread
- **Flaw:** Markout was measured from the fill price, so widening the spread raised the markout, lowered toxicity and tightened the spread again (a feedback loop).
- **Fix:** Price-impact-only markout, max(0, -s*(mid(t+h) - mid(t))).
- **Evidence:** `test_entry1_widening_spread_does_not_change_toxicity_markout`

### 2. Over-strict shield invariant
- **Flaw:** |P| + B <= cap blocked buys that reduce a short position.
- **Fix:** Directional invariants P + B <= cap and -P + S <= cap.
- **Evidence:** `test_entry2_buy_reducing_short_passes_shield`

### 3. Collinear fair-value features
- **Flaw:** An AI review suggested regressing on both microprice-mid and imbalance; a cross-check showed they differ only by a spread/2 factor.
- **Fix:** Regress on [imbalance, signed_flow] only.
- **Evidence:** `test_entry3_fair_value_features_are_non_collinear`

### 4. Ambiguous inventory normalization
- **Flaw:** q/cap was used with an unscaled gamma that appeared in two terms.
- **Fix:** Inventory q is denominated in lots.
- **Evidence:** `test_entry4_inventory_skew_uses_lots_not_normalized_cap`

### 5. Toxicity froze on a pulled side
- **Flaw:** Toxicity updated only on fills, so a pulled side never saw a fill and never recovered.
- **Fix:** Per-step decay toward the prior, plus cooldown and probation states.
- **Evidence:** `test_entry5_toxicity_decays_with_zero_fills_and_resumes`

### 6. Volatility collapse on the tick grid
- **Flaw:** Clipping returns purely relative to sigma let sigma collapse when most returns were zero.
- **Fix:** Clip at max(c*sigma, 1 tick) and enforce vol_min_ticks.
- **Evidence:** `test_entry6_volatility_does_not_collapse_on_tick_grid`

## Build stage

### 7. Unused test imports
- **Flaw:** Dead imports in the test suite.
- **Fix:** Removed; ruff and mypy --strict now pass.
- **Evidence:** `make lint`

### 8. Taker spread-crossing and frozen-config mutation
- **Flaw:** Quotes could cross the spread and take liquidity; tests mutated frozen config dataclasses.
- **Fix:** Post-only clamp in AegisStrategy.step(), tighter RLS prior bounds, dataclasses.replace in tests.
- **Evidence:** `make test`
