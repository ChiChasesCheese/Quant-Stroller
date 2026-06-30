# Does the 52-week-high momentum anomaly survive honest validation?

**Anomaly (George & Hwang 2004).** A stock's *proximity to its 52-week high* — `close / max(close over trailing 252 days)`, a number in (0, 1] — is an anchoring proxy: investors treat the prior high as a reference point and under-react near it, so stocks sitting close to their 52-week high are claimed to keep winning, *better* than ordinary past-return (12-1) momentum predicts.

**Claim under test.** On the committed `market_data/` US-equity baseline, does a dollar-neutral long-short book on 52-week-high proximity (1) clear the framework's honest-validation battery, and (2) beat plain 12-1 momentum built the same way?

Reproduce: `uv run python -m research.high52w_research`

## Method (strictly causal — no lookahead)

- **Data:** 30 liquid large-caps committed under `market_data/us/stock/` (AAPL, ABT, ACN, ADBE, AMGN, AXP, BA, BAC, BLK, C, CAT, CL, CMCSA, COP, COST, CSCO, CVX, DE, DHR, DIS, GILD, GS, HD, IBM, JNJ, MCD, MSFT, ORCL, PG, TXN), loaded via `CsvBarStore` exactly as `research/citadel_book_e2e.py` does. **2008-01-02 → 2022-12-30, 3776 daily returns (15.0y).**
- **52w-high signal:** `signal_t = close_t / (252-day rolling max close)_t`, in (0, 1].
- **Momentum benchmark:** trailing 12-month cumulative return skipping the most recent month (231/21-day, the standard 12-1).
- **Book construction (identical for both):** each day rank cross-sectionally; long the top tercile, short the bottom; demean to dollar-neutral, scale to gross 1; **lag one day** (`.shift(1)` — signal formed through t-1 earns return t).
- **Honest validation** (`quant.experiment.stats.honesty_report`, `n_trials=10`): naive vs Lo (autocorrelation-corrected) Sharpe, PSR = P(true Sharpe > 0), Minimum Track Record Length vs observed, Harvey-Liu multiple-testing haircut. `significant` requires PSR ≥ 0.95 **and** a positive surviving Sharpe.
- **CPCV** (`combinatorial_purged_split`, `n_groups=6`, `n_test_groups=2`, `embargo=10`; `reconstruct_cpcv_paths`): the OOS Sharpe *distribution*, not a point estimate.

## Result

| metric | **52w-high** | 12-1 momentum |
|---|---|---|
| naive Sharpe | **−0.272** | −0.008 |
| Lo Sharpe (autocorr-corrected) | **−0.294** | −0.009 |
| PSR  P(SR > 0) | **0.146** | 0.487 |
| MinTRL required vs observed | **∞ vs 15.0y** | ∞ vs 15.0y |
| Harvey-Liu haircut (10 trials) | **100 % cut → surviving SR +0.000** | 100 % cut → +0.000 |
| CPCV test-block OOS Sharpe (15 windows) | mean **−0.245**, std 0.330, min −0.865, max +0.196 | mean +0.054, std 0.353, min −0.448, max +0.802 |
| `significant`? | **False** | False |

**Note on CPCV paths.** The reconstructed C(N−1,k−1) full-timeline paths have Sharpe std ≈ 0 here *by construction*: the book is formed causally (there is no fit, hence nothing to overfit), so every path covers the same dates with the same per-day returns. The honest source of out-of-sample variation is the **per-test-block Sharpe** across the 15 purged C(6,2) test windows — each a different sub-period/regime — reported above. For the 52w-high book that distribution is centred *negative* (mean −0.245) and only one window (max +0.196) is even mildly positive.

## Verdict: **REJECT**

The 52-week-high anomaly does **not** survive honest validation on this committed baseline. Three independent gates fail:

1. **Wrong sign.** The book's full-sample Sharpe is **negative** (−0.27 naive, −0.29 Lo). Over 2008–2022, on these 30 large-caps, *buying* names near their 52-week high and shorting the laggards lost money.
2. **No significance.** PSR = 0.15 (≪ 0.95 bar); MinTRL is ∞ (a negative-Sharpe stream is never significant for any length); the Harvey-Liu haircut at 10 trials removes 100 % of an already-negative edge.
3. **OOS regime-fragility.** The CPCV test-block Sharpe is negative in the mean (−0.245) and in 14 of 15 sub-periods — not a robust-but-noisy positive edge, just consistently absent.

**Does it beat plain momentum? No.** On every honest metric 52w-high is *worse* than the plain 12-1 momentum benchmark (naive Sharpe −0.272 vs −0.008; PSR 0.146 vs 0.487; CPCV OOS mean −0.245 vs +0.054). The anchoring story's core selling point — that proximity-to-high dominates ordinary momentum — is not borne out here; if anything it is the weaker of two signals that both fail to be significant.

## Caveats (why this is a fair REJECT, not a botched test)

- **Universe, not anomaly.** 30 hand-picked survivor large-caps is a tiny, survivorship-tilted, low-dispersion cross-section — terciles are 10 names each, and George & Hwang's effect is a broad-universe cross-sectional anomaly (thousands of names, including small/mid-caps where anchoring under-reaction is strongest). The honest read is **"unproven / absent on the committed large-cap baseline"**, and the right next step is to re-run on the survivorship-free `SP500Universe` PIT panel (`sp500_close_panel`) before any stronger claim. This requires on-demand price fetch for ~1200 names (network), so it is out of scope for the no-network committed-data mandate of this study.
- **No transaction costs were even applied** — and the gross signal is *already* negative, so costs would only deepen the rejection. A PASS here was never close.
- The method is strictly causal (`.shift(1)`, purged/embargoed CPCV); the negative result is not a lookahead or leakage artifact.

**Bottom line:** on the committed US large-cap baseline, the 52-week-high anomaly is rejected and does not beat plain momentum. An honest REJECT.
