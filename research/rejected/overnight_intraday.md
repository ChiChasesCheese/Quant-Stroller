# REJECTED — Overnight-vs-intraday cross-sectional L/S (BACKLOG C4)

**Date:** 2026-07-06   **Scripts:** `research/overnight_intraday_e2e.py` (rigorous e2e), factor lib `src/quant/alpha/overnight_intraday.py`
**Verdict:** REJECT under the tightened routine criteria — 0 / 72 configurations pass criterion (I), and the corr-diversifier escape hatch (II) is closed because standalone Sharpe is negative.

## Mechanism (well-cited)

Each daily bar splits into two sessions: overnight `open_t / close_{t-1} - 1` and intraday `close_t / open_t - 1`. The empirical fact that overnight returns dominate long-run equity performance while intraday is flat is documented in Berkman-Koch-Tuttle-Zhang (2012), Lou-Polk-Skouras (2019, JFE), Bogousslavsky (2021, JF), and Aboody-Even-Tov-Lehavy-Trueman (2018). Two conjectures follow:

- **Overnight persistence** — high recent overnight returns predict more overnight tomorrow (retail attention / slow-moving flow).
- **Intraday reversal** — high recent intraday returns partially reverse the next day (liquidity providers get paid to warehouse imbalance).

Three cross-sectional signals were tested: `overnight_score` (persistence), `intraday_score` (reversal, sign-flipped so higher = expected to outperform), and `overnight_minus_intraday_score` (their sum — the combined spread).

## Basket-level asymmetry — confirmed but not by itself tradeable

The two-session split of the equal-weight basket does show the anomaly:

| universe | overnight Sharpe | overnight ann.ret | intraday Sharpe | intraday ann.ret | total Sharpe |
|---|---|---|---|---|---|
| 16 broad/sector ETFs | **+0.81** | +7.9% | +0.14 | +1.7% | +0.60 |
| 90 US equities | **+0.67** | +7.5% | +0.43 | +6.2% | +0.73 |

That's a **systematic** premium, not a cross-sectional signal — every name benefits from it, so an L/S sort that longs high-overnight vs shorts low-overnight has *both legs* getting paid the overnight premium and nets out.

## What was tested (rigorous, gated, multiple-testing-aware)

3 signals × 2 universes (16 ETFs / 90 US equities) × 3 lookbacks (10/21/42d) × 2 costs (5 / 10 bps) × 2 rebalance frequencies (daily / monthly) = **72 configurations** through the gated `run_experiment` chokepoint. Every run was charged `n_trials = 72` — the full sweep — so the DSR gate is honest about the multiple-testing haircut.

For each config we recorded: DSR verdict, headline OOS Sharpe, MaxDD, 5-fold per-fold Sharpes (**worst fold, not just median**), 70/30 train/test Sharpe, regime decomposition (2008 / 2020 / 2022), correlation with an equal-weight buy-and-hold sleeve, and parameter stability across neighbouring lookbacks.

## Result — nothing passes (I), nothing passes (II)

**Criterion (I.1) — basket OOS Sharpe ≥ 1.0, worst fold ≥ 0, MaxDD ≤ 30%:**  **0 / 72** rows.
**Criterion (I.2) — basket OOS Sharpe ≥ 0.5 (net) AND corr < 0.4:**  correlations are indeed low (−0.28 to +0.10), but the required *positive net Sharpe ≥ 0.5* condition fails everywhere — best row is +0.25 Sharpe, MaxDD −47%, and its **worst fold is −0.62**.

Best-of-72 (all still REJECT):

| variant | universe | lb | cost bps | rebal | Sharpe | MaxDD | worst fold | 70/30 train→test |
|---|---|---|---|---|---|---|---|---|
| intraday_reversal | etf | 10 | 5 | monthly | +0.25 | −47.4% | −0.62 | +0.07 → +0.07 |
| overnight_minus_intraday | etf | 10 | 5 | monthly | +0.12 | −47.3% | −0.25 | −0.19 → +0.15 |
| intraday_reversal | etf | 10 | 10 | monthly | +0.14 | −51.8% | −0.71 | −0.04 → −0.03 |
| overnight_persist | etf | 10 | 5 | monthly | +0.08 | −48.9% | −0.33 | −0.48 → +0.24 |
| overnight_persist | us90 | 21 | 5 | daily | −0.24 | −60.1% | −1.57 | −0.80 → +0.07 |

Daily-rebalance variants are catastrophic at even the baseline 5 bps (Sharpes −0.4 to −1.5), and worse at 10 bps (−1.0 to −1.5). Monthly rebalancing rescues cost sensitivity but the underlying cross-sectional signal is either near-zero or has severe fold dispersion.

Full 72-row table is in the script output (`/tmp/oi_run.log` from the run).

## Additional flags

- **Fold instability.** Best-of-72 `intraday_reversal etf` still has 5-fold Sharpes `[+0.19, -0.62, +0.16, +0.60, +0.51]` — a −0.62 fold behind an average that just clears zero. The routine's "worst fold ≥ 0" gate is violated everywhere.
- **Parameter sensitivity is huge.** Monthly rebal, 10 bps, ETF universe, neighbouring lookbacks 10/21/42:
  - `overnight_persist`: [−0.01, −0.18, −0.29] (best-worst deviation 4672% — Sharpes near zero flip sign easily)
  - `intraday_reversal`: [+0.14, −0.37, −0.15] (best-worst dev 361%)
  - `overnight_minus_intraday`: [+0.03, −0.09, −0.07] (best-worst dev 420%)
- **Regime story is inconsistent.** Some variants have +COVID (+11% to +31%) but nothing consistent through 2022 — some +17%, some −32%. Not a defensive sleeve.
- **Correlation with buy-and-hold** ranges from −0.28 to +0.10 — a mechanical dollar-neutral consequence, not evidence of "true" diversification when the strategy itself is a losing book.

## Why the anomaly doesn't turn into a factor

- Overnight-vs-intraday is a **systematic** two-session split of the market's premium, not a cross-sectional dispersion. The basket-level asymmetry masks a factor whose loading is nearly identical across large-cap US names — long-short cancels the piece you want to isolate.
- The cross-sectional dispersion that *does* exist is dominated by microstructure noise on a 10–42 day lookback, so at daily rebalance costs devour the tiny signal (turnover ≈ 400% / month) and at monthly rebalance the signal has decayed.
- Attention/retail-flow interpretations are typically strongest in mid/small caps outside our universe (Lou-Polk-Skouras run on CRSP breadth) — the 90-name US baseline is too shallow and too high-quality for the effect to survive.

## What would justify a retry (not now)

- **Wider universe (survivorship-free ~1000 names).** The Lou-Polk-Skouras finding lives in the mid/small-cap tail; this would require the PIT S&P 500 constituents work already in the BACKLOG infra queue (member OHLC on-demand + open prices).
- **Intraday bars.** Overnight vs intraday intra-day timing has structure that daily OHLC hides — but repo's intraday depth is 120 days and is already gated on R2 storage.
- **Attention proxy.** Combining overnight momentum with a retail-attention feature (Google Trends / Robinhood 13F trace) may separate the attention-driven leg. The plain-price version tested here does not do that.

## What is NOT allowed as a retry

- Cherry-picking the single positive fold, or reporting the ETF `intraday_reversal lb=10 monthly 5bps +0.25` as a "diversifier" — it fails (I) and its worst fold is −0.62 (routine's guard against soft-passes explicitly disallows this).
- Rebranding as a "long overnight only" single-name equity strategy (SPY buy-at-close, sell-at-open). That is a well-known systematic tilt, high-turnover, ~250% annual round-trip, that dies to 5 bps of realistic costs and is essentially the same headline the basket decomposition already reports.

---
