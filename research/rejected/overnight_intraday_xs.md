# REJECTED — Overnight-vs-intraday cross-sectional tug-of-war (Lou-Polk-Skouras 2019) on the US 90-name baseline

**Date:** 2026-07-08   **Script:** `research/overnight_intraday_xs_e2e.py`
**Verdict:** REJECT. Standalone Sharpe is **negative** on every fold-averaged parameterisation, and every single cell in the sweep flips deeper into the red once cost is doubled. The one nice thing (near-zero correlation to SPY / cs_momentum) does not rescue a book whose expected return is below zero.

## Thesis and what we tried

Lou, Polk & Skouras (*JFE* 2019, "A tug of war: overnight versus intraday expected returns") document that the two disjoint sessions of a US equity trading day carry **opposite** cross-sectional signals:

- **Overnight** (close→open) captures institutional / after-hours flow and *persists* — last night's gainers tend to gap up again.
- **Intraday** (open→close) captures retail attention flow and *reverses* — today's daytime winners give it back the next day.

Combining the two:

```
score_i(t) = mean_{k=1..L} overnight_ret_i(t-k+1) - mean_{k=1..L} intraday_ret_i(t-k+1)
```

Long the top decile, short the bottom decile (dollar-neutral, weekly rebalance). This is not a bare momentum / reversal variant: standard 12-1 momentum uses *close-to-close* returns and blends the two components — the tug of war cancels. The LPS spread reads them separately.

Universe: the committed 90-name US large-cap baseline (`market_data/us/stock/*.csv`, 2004-01-02 → 2026-07-02, 5660 sessions × 90 names), full OHLC daily bars. Costs: 5 bps single-side single-line, 10 bps 2× stress. Rebalance: weekly (holding=5) or biweekly (holding=10). Purged 5-fold walk-forward via `run_experiment` + a 70/30 hold-out check.

## Results (12-cell grid × 5 folds each)

Pooled OOS Sharpe on the whole basket, plus the 5-fold dispersion (**worst** fold is what strict criterion (I) requires ≥ 0):

| lookback | holding | 5 bps Sharpe | worst fold | 10 bps Sharpe | worst fold (2×) |
|---:|---:|---:|---:|---:|---:|
| 3  | 5  | −0.265 | −0.591 | −0.709 | −1.183 |
| 3  | 10 | +0.002 | −0.887 | −0.229 | −1.080 |
| 5  | 5  | −0.241 | −1.068 | −0.672 | −1.656 |
| 5  | 10 | −0.019 | −0.913 | −0.245 | −1.231 |
| 10 | 5  | −0.222 | −0.558 | −0.550 | −0.841 |
| **10** | **10** | **+0.182** | **−0.499** | −0.049 | −0.822 |

Best cell (lookback 10 / holding 10 / 5 bps) is Sharpe **+0.18** — well below the 1.0 bar for "independent alpha" and well below the 0.5 bar for "true diversifier"; and its worst fold is still **−0.50**, breaking criterion (I)'s "worst fold ≥ 0" clause.

Every single cell in the grid goes deeper negative at 2× cost. **Nothing survives cost robustness.**

70/30 split at the headline (lookback 5 / holding 5): train Sharpe **−0.065**, test Sharpe **−0.040** — the underperformance is *stable*, not a tail artefact.

## Regime breakdown (headline params, pooled OOS)

The pooled OOS from 5-fold CV only fires from ~2011 onward (folds 1-2 are the training block).

| regime | n | Sharpe | total |
|---|---:|---:|---:|
| 2011-2015 low-vol bull | 191 | −1.15 | −12.1% |
| 2016-2019 QE era | 1006 | −0.51 | −27.9% |
| 2020-2021 COVID + reopening | 505 | −0.48 | −25.6% |
| **2022 rate-hike bear** | 251 | **+1.13** | **+31.5%** |
| 2023-2026 AI-led bull | 877 | −0.28 | −24.8% |

The **only** regime in which this book earns is the 2022 bear. The mechanism is intuitive — dollar-neutral overnight-momentum-minus-intraday-reversion catches a small anti-beta tilt exactly when the beta-heavy longs of the day-session bleed — but the crisis-alpha premise (task criterion (I) note 3, "抗跌要实测") is only earned once; in every other window the book gives it back and then some.

## Correlations against existing baselines

Pearson correlations of the daily OOS P&L series over the shared ~2830-day window:

| vs | correlation |
|---|---:|
| SPY buy-and-hold          | +0.005 |
| equal-weight 90-name basket | +0.003 |
| long-only 12-1 cross-sectional momentum | +0.059 |

Machine-null-hypothesis low correlation. But this is **exactly** the failure mode the task warned about (教训 #1): a market-neutral book is mechanically decorrelated regardless of whether it has alpha. Combining that fact with a *negative* standalone Sharpe means it fails criterion (II) — "corr < 0.4 is not a free-pass, standalone Sharpe still needs ≥ 0.5 net".

## Deflated Sharpe

`run_experiment` gate at headline params (lookback 5 / holding 5 / 5 bps), with `n_trials=6` (the honest count of the grid this note walks through):

```
verdict = REJECT
gate deflated_sharpe: Sharpe -0.24, P(real|6 trials) = 0.02  (need 0.95)
```

The DSR gate fails independently of the multiple-testing haircut — the raw Sharpe is already negative.

## Why LPS is dead on this data

Three plausible reasons the JFE 2019 result does not survive here:

1. **Post-publication decay.** LPS was a 2019 flagship. Its signal was in institutional discussions by 2020 and a decade of quant crowding has almost certainly compressed it — every other well-published anomaly on this repo shows the same pattern (see `research/BACKLOG.md` REJECTED section: momentum, reversal, turn-of-month all decayed post-publication).
2. **Wrong universe.** LPS built its spreads on the full CRSP cross-section — thousands of names of every market cap. This baseline is 90 US mega-caps (SPY-tier). The overnight anomaly is well-known to be *strongest* on smaller / less-liquid names where retail-vs-institutional segregation is sharpest; the top-90 mega-cap universe has almost none of that structural discretion left. Retesting on a bigger, PIT S&P-500 constituent panel would be more honest — but the data is not committed and the sandbox does not have EODHD paid access to fetch the missing 1,100 tickers here.
3. **Cost sensitivity is textbook fatal.** Even at 5 bps single-side, a decile-vs-decile weekly-rebalance L/S burns ~50 bps/week of turnover cost — 26%/yr gross drag on a signal whose gross information ratio was already fragile.

## Would we retry?

Only under a genuinely new condition (task rule: `## REJECTED` items require a "what changed and why" argument):

- A **PIT survivorship-free 1500-name universe** (S&P 500 constituents *at date*, or the fornax jqdata full-universe overlay via CN), where the LPS mechanism has documented breadth. `SP500Universe` already exists in the codebase — the missing piece is the historical price data for the ~1100 delisted/dropped constituents, which requires EODHD (backlog item under "EODHD L0 raw archive"). That is the honest gate before spending another agent-shift on this.
- An **event-time reformulation**: LPS 2019 in fact reports the strongest effect around scheduled announcements. A conditional signal ("only rank names inside an earnings-adjacent window") on EODHD earnings data is a different experiment, orthogonal to what this note tested.

Without one of those, "same signal, different params" is data-snooping. **This axis is closed on the committed baseline.**

## What ships from this branch

Even though the strategy is rejected, three artefacts are new and cleanly tested:

1. `quant.alpha.overnight.OvernightReturn` — `open[t] / close[t-1] - 1`, NaN-safe.
2. `quant.alpha.overnight.IntradayReturn` — `close[t] / open[t] - 1`, NaN-safe.
   Both are invariants of `(1 + on)(1 + intra) == close.pct_change()`.
3. `quant.strategy.overnight_intraday_xs.OvernightIntradayXS` — dollar-neutral L/S cross-section with the LPS score, purged-CV-compatible via a `signal_fn(bundle)` adapter.

These are useful primitives for any future overnight-intraday experiment (e.g. long-only decile tilt, event-conditional variants). 13 unit tests (`tests/test_overnight_intraday_xs.py`), covers factor identity, dollar-neutrality, empty / short-history / hand-cases / truncation-invariance / rebalance-hold / bundle contract. `mypy --strict` + `ruff` clean.
