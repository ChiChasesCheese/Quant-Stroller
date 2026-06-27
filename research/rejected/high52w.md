# REJECTED — Cross-sectional 52-week-high momentum (George & Hwang 2004)

**Date:** 2026-06-26
**Branch:** `agent/strategy-2026-06-26-high52w`
**Topic (BACKLOG C8):** cross-sectional 52-week-high momentum, unblocked by the multi-stock baseline.
**Verdict:** **REJECT.** Fails acceptance (I)+(II) decisively, and — critically for this topic —
**does not beat plain 12-1 momentum**; it is a worse, ~0.82-correlated relabeling of it. The
beta-neutral anchor alpha (long-short spread) is outright **negative** over the sample.

---

## 1. Motivation & mechanism

George & Hwang (*The 52-Week High and Momentum Investing*, J. Finance 2004) argue the trailing
52-week high is a psychological **anchor**: news that pushes a price toward its salient high meets
seller reluctance to mark it past that level, so price under-reacts and keeps drifting. They report
this anchor *dominates and subsumes* Jegadeesh-Titman raw-price (12-1) momentum because it is a
*level*, not a path-dependent return.

- **Signal (per stock):** `ratio[t] = close[t] / max(high[t-251..t])` ∈ (0, 1]; 1.0 = at the high.
- **Long-only tilt (shippable form):** rank cross-sectionally, long top-K nearest the high,
  equal-weight, monthly rebalance. Runs on `PortfolioEngine` (long-only).
- **Long-short spread (research only):** long top 30% / short bottom 30%, dollar-neutral — isolates
  the anchor alpha with market beta removed. (Engine here is long-only, so this lives in the harness.)
- **Causality:** the rolling max is strictly backward-looking; the engine `shift(1)`s weights at
  execution. No look-ahead (proven by truncation-invariance unit tests).

Implementation kept as a tested artifact for future retries:
`src/quant/alpha/high52w.py` (`High52WRatio` Factor, spec-exact high-based ratio),
`src/quant/strategy/high52w.py` (`High52WMomentum` PortfolioStrategy),
`tests/test_high52w.py` (14 tests incl. no-lookahead), harness `research/high52w_research.py`.

## 2. Data (audited before backtesting — hard gate)

Universe: **60 liquid US large/mid-cap single names** (no ETFs — a cross-sectional stock factor needs
single-name dispersion), sector-diversified, loaded cache-first via `load_bars(..., CsvBarStore())`.
New CSVs committed on this branch under `market_data/us/stock/`.

`audit_bars` per symbol + `audit_universe`: **0 FAILs**, 58/60 `OK`, 2 `WARN` (META/AVGO shorter
history but ≥14y, above the 2y FAIL floor). Span 14.1–22.5y, min-detectable-Sharpe ≈ 0.4. Full
receipts: `research/high52w_audit.json`. Representative (AAPL):

```json
{"symbol":"us.stock.AAPL","n_bars":5656,"span_years":22.48,"worst":"ok","ok":true,
 "checks":[{"schema":"ok"},{"sample_size":"ok, min detectable Sharpe ~0.41"},
           {"ohlc_sanity":"ok"},{"constant_series":"ok"},{"staleness":"ok"},
           {"outliers":"ok"},{"freshness_regimes":"ok, covers GFC/COVID/Hike"}]}
```

**Universe-level WARN — survivorship (expected, handled honestly):**
`survivorship: WARN — no series ends early → universe likely excludes delisted/dead names`.
This is a *current-name* basket, so it omits names that delisted/died. **Bias direction matters and
cuts against the strategy both ways:**
- *Long-only leg:* survivorship biases results **upward** (we only ever hold survivors). Even with
  this tailwind the long-only Sharpe is only 0.59 — the unbiased number is **worse**. → strengthens reject.
- *Short leg of the L/S:* survivorship **removes** the dead-stay-dead losers we would have shorted
  profitably, biasing the spread **downward**. So the −0.40 L/S Sharpe is, if anything, pessimistic —
  but we cannot rescue it to positive without the delisted tape, which this baseline does not have.

## 3. Validation results (US equity anchor, 2004-01 → 2026-06, 5bps unless noted)

### Headline — long-only top-10, monthly (the shippable form)

| metric | 5 bps | 10 bps (2×) |
|---|---|---|
| Full-sample Sharpe | **0.59** | 0.55 |
| MaxDD | **−44.2%** | −44.6% |
| CAGR | 8.9% | — |

- **70/30:** train Sharpe 0.63 → **OOS test Sharpe 0.53**, test MaxDD −31.0%.
- **5-fold expanding walk-forward (OOS Sharpe per fold):** `0.14, 1.47, 0.65, 0.50` →
  mean 0.69, **worst fold 0.14**. At 2× cost: `0.10, 1.41, 0.61, 0.45`, worst 0.10.
- **Param stability (full-sample Sharpe):** k5 0.55 / **k10 0.59** / k15 0.66; w200 0.58 / w300 0.63;
  hold 5 0.47 / hold 63 0.70. Stable (≤20% drift) — *but stably mediocre*, not stably strong.
- **Regime decomposition:** GFC-08 **−0.76** (ret −35.8%, MaxDD −44%), Bull 20-21 +0.64,
  Hike-22 −0.27, 23-25 +0.68. Pro-cyclical and crashes in 2008 — no defensive value.
- **high-based vs close-based ratio** daily-return corr **0.980** (the two readings are interchangeable).

### Incremental-value gate (the decisive test for this topic)

Same 60-name universe, same engine, same monthly top-10:

| strategy | full-sample Sharpe |
|---|---|
| **52-week-high (this)** | **0.59** |
| plain 12-1 momentum | **0.82** |
| cs_momentum (28d, existing book) | 0.73 |
| SPY buy & hold | 0.54 |

**Correlation matrix (daily returns):**

| | high52w | plain_mom | cs_mom | SPY |
|---|---|---|---|---|
| high52w | 1.00 | **0.82** | **0.82** | 0.83 |
| plain_mom | 0.82 | 1.00 | 0.78 | 0.85 |
| cs_mom | 0.82 | 0.78 | 1.00 | 0.84 |
| SPY | 0.83 | 0.85 | 0.84 | 1.00 |

52wh is **0.82-correlated** with both plain momentum and the existing cs_momentum, **0.83** with SPY,
and **underperforms both** momentum cousins as well as barely topping plain SPY beta. George-Hwang's
"the anchor dominates raw momentum" does **not** replicate on this liquid mega-cap universe — here it
is *dominated by* raw momentum.

### Beta-neutral anchor alpha — long-short spread (top/bottom 30%, monthly)

| | Sharpe | MaxDD | CAGR |
|---|---|---|---|
| **52wh L/S** | **−0.40** | −88.0% | −7.9% |
| plain-mom L/S | +0.25 | −56.3% | — |

- 52wh L/S 5-fold Sharpe: `−0.76, −0.44, −0.51, −0.15`, **worst −0.76** — negative in every fold.
- L/S corr to plain-mom L/S **0.64**; corr to SPY −0.44. Only positive regime: Hike-2022 (+0.77,
  a brief flight-to-quality), negative everywhere else.

With market beta stripped out, the pure 52-week-high anchor produces **negative** risk-adjusted
returns on this universe. The long-only headline's positive Sharpe is essentially borrowed equity beta.

## 4. Why it fails — against the acceptance bar

- **(I).1 independent alpha (5-fold OOS Sharpe ≥ 1.0, worst ≥ 0, MaxDD ≤ 30%):** FAIL. OOS mean 0.69
  (test 0.53), MaxDD **−44%** breaks the 30% cap, GFC fold 0.14.
- **(I).2 true diversifier (OOS Sharpe ≥ 0.5 *and* corr < 0.4):** FAIL. Corr to existing book is
  **0.82–0.83**, nowhere near 0.4 — it adds a correlated, lower-Sharpe clone, not diversification.
- **(II) gates:** headline already fails; on top of that the topic-specific incremental-value gate is
  failed (0.59 < 0.82 plain momentum, 0.82 correlated) → "momentum in disguise, and a worse one."
- **Multiple-testing self-check:** results reported on default GH-style params (252d / monthly /
  top-10); the param sweep shows no neighbor clears 1.0 either, so no cherry-pick rescues it.

## 5. Honest read & when it would be worth retrying

This is not a data/plumbing failure — the data cleared the audit and the signal is correctly,
causally implemented. The anomaly genuinely does **not** show up here, which is consistent with the
literature: the 52-week-high effect is strongest in **small/mid caps** with high information
uncertainty and weak analyst coverage. A 60-name mega-cap universe is precisely where anchoring is
arbitraged away, and post-2004 (out of GH's 1963–2001 sample) raw momentum itself has decayed.

Conditions under which a retry could be justified (each is a *new mechanism/data* argument, not a
re-run):
1. **Broad small/mid-cap universe (300–1000 names)** incl. delisted tape — needs a survivorship-free
   source (not the current curated baseline). Decile sorts are meaningless at 60 names.
2. **Sector-neutral / industry-demeaned ranking** — GH's effect is partly an industry bet; neutralize
   it and the L/S may behave differently.
3. **A real long-short engine** (BACKLOG infra TODO) to evaluate the dollar-neutral spread as a
   shippable market-neutral sleeve rather than a research-harness PnL.

Absent (1)+(2), do not re-attempt cross-sectional 52-week-high on a large-cap basket — it is a
correlated, lower-Sharpe momentum relabel here.
