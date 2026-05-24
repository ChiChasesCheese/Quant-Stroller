# Cointegration Pairs Trading — a market-neutral diversifying overlay

**Strategy:** `quant.strategy.pairs_trading.CointegrationPairs`
**Date:** 2026-05-24
**Verdict:** **Accept as a diversifying overlay**, not as a standalone alpha
engine. Acceptance rests on **criterion #2 (return correlation < 0.4 with every
existing strategy — met strongly and robustly)** and **criterion #3 (crisis
convexity — GFC Sharpe 1.02, 2015-16 selloff Sharpe 1.46)**. Criterion #1 (OOS
Sharpe ≥ 1.0 + parameter stability) is **not** met and we say so plainly below.

---

## 1. Motivation & economic thesis

Two assets driven by the same economic factor — a beverage duopoly (KO/PEP), a
sector ETF and its largest constituent (XLF/JPM), two mega-cap tech peers
(MSFT/AAPL) — trade at a stable long-run *ratio*. Idiosyncratic order flow
pushes that ratio away from equilibrium; absent a structural break it reverts.
We do not bet on direction; we bet that the **spread** mean-reverts. The
position is dollar-neutral (long one leg, short the other in the hedge ratio),
so the common market factor cancels and only the relative mispricing remains.

Why bother, given the modest standalone Sharpe? Because the existing book —
`cs_momentum`, `dual_momentum`, `risk_parity`, `trend_following`,
`topk_momentum_rp`, … — is *entirely long-biased*. Those strategies' pairwise
return correlations sit at **0.6–0.99** (see §6): they are all variations on
"harvest beta + cross-sectional momentum" and would draw down together in a
correlated selloff. A dollar-neutral spread trade carries ~zero net market beta,
so its return stream is mechanically orthogonal — and it earns *most* precisely
when correlations spike and spreads blow out (2008, 2015-16), which is when the
momentum book whipsaws. The sleeve is a hedge, not a return engine.

References: Gatev–Goetzmann–Rouwenhorst (2006); Engle–Granger (1987);
Vidyamurthy (2004).

## 2. Formula

For each pair `(a, b)`, in log prices `x = ln Pₐ`, `y = ln P_b`:

```
βₜ = Cov_L(x, y) / Var_L(y)                 # rolling hedge ratio, window = lookback
αₜ = mean_L(x) − βₜ·mean_L(y)               # rolling intercept
sₜ = xₜ − βₜ·yₜ − αₜ                         # spread
zₜ = (sₜ − mean_Z(s)) / std_Z(s)            # z-score, window = z_window
```

Dollar-neutral weights (spread return is `rₐ − β·r_b`, so the hedge is `(1, −β)`
normalized to gross budget `g`):

```
long-spread  (z ≤ −entry_z):  wₐ = +g/(1+β),  w_b = −g·β/(1+β)
short-spread (z ≥ +entry_z):  wₐ = −g/(1+β),  w_b = +g·β/(1+β)
exit to flat:                 |z| ≤ exit_z  (reverted)  OR  |z| ≥ stop_z (broke)
```

Two implementation choices that matter:
- **β > 0 guard.** A non-positive rolling β means the legs have decohered; we
  stay flat rather than put on a nonsensical "hedge".
- **Freeze weights at entry.** Re-deriving `(wₐ, w_b)` every bar from a drifting
  β churns both legs daily; freezing cuts measured turnover ~3× and is what
  makes the (thin) edge survive 5 bps/side costs.

Defaults: `lookback=90, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0,
gross=1.0`. Multi-pair: each pair gets `g = gross/len(pairs)`; per-asset weights
are summed.

## 3. Data & methodology

**Traditional market is the only acceptance anchor.** Per the task's
market-selection discipline, crypto appears only as a cross-check (§7).

- **Source.** yfinance/ccxt are blocked in the sandbox (host not in allowlist).
  The only reachable *equity/ETF* daily-OHLC source is the "Huge Stock Market
  Dataset" (Marjanovic, CC0) mirrored on `raw.githubusercontent.com`. Loader:
  `research/data_loader.py::fetch_stock`.
- **Cutoff (disclosed).** History start → **2017-11-10**. We cannot reach
  2018–2025 equity data; the regime breakdown therefore uses the regimes the
  data *does* span — 2008 GFC, 2011, 2015-16 — which give genuine multi-regime
  coverage even though they are not the 2020-2025 windows the task names.
- **Universe.** KO, PEP, JPM, MSFT, AAPL (stocks); XLF, XLK, SPY, QQQ (ETFs).
  Common window 2005-03-01 → 2017-11-10, **3199 daily bars (~12.7 yr)**.
- **Costs.** 5 bps per side per leg (US equity). **Crypto: 10 bps.**
- **OOS.** 70/30 split + 5-fold expanding window. No parameter was tuned in
  sample — defaults are literature values (2σ entry, ~3-month formation).
- **Pairs chosen a-priori on economic grounds**, not on Sharpe. 3 PRIMARY pairs
  (strong story) + 2 WEAK pairs (SPY/QQQ, XLK/MSFT) included specifically to
  show the result is not destroyed by adding weaker pairs.

Reproduce: `uv run python research/pairs_trading_backtest.py`

## 4. Cointegration evidence (full sample, log levels)

| pair       | β    | ADF t | half-life (d) | note |
|------------|------|-------|---------------|------|
| KO/PEP     | 1.01 | −2.04 | 257           | PRIMARY — best behaved |
| XLF/JPM    | 0.61 | −1.63 | 768           | PRIMARY |
| MSFT/AAPL  | 0.31 | −1.01 | 609           | PRIMARY |
| SPY/QQQ    | 0.64 | −1.71 | 359           | weak |
| XLK/MSFT   | 0.92 | −3.10 | 118           | weak |

Engle–Granger 5% critical ≈ −3.34. **Honest read: no pair clears strict
full-sample cointegration** (KO/PEP and XLK/MSFT come closest). Over 12 years
the relationships *drift*, which is exactly why the strategy uses a **rolling**
β and a short z-window — it trades shorter-horizon relative-value reversion, not
a stable 12-year cointegrating vector. This is a real limitation, not hidden.

## 5. Primary results (US equities/ETFs)

**PRIMARY 3-pair portfolio** (KO/PEP, XLF/JPM, MSFT/AAPL):

| metric | full sample | IS (70%) | OOS (30%) |
|--------|-------------|----------|-----------|
| Sharpe | 0.51 | 0.46 | **0.64** |
| CAGR | 2.51% | — | — |
| Max DD | −9.46% | — | −3.84% |
| Total return | +36.9% | — | — |

**Expanding 5-fold walk-forward (PRIMARY):** mean Sharpe +0.20, **only 2/5 folds
positive**.

| fold | window | Sharpe | maxDD |
|------|--------|--------|-------|
| 1 | 2008-12 → 2010-09 | −0.35 | −6.1% |
| 2 | 2010-09 → 2012-07 | −0.13 | −3.6% |
| 3 | 2012-07 → 2014-04 | +0.76 | −1.9% |
| 4 | 2014-04 → 2016-02 | +1.10 | −3.6% |
| 5 | 2016-02 → 2017-11 | −0.36 | −3.5% |

The edge is **regime-concentrated**, not uniform — it works in dislocation/
recovery windows and bleeds mildly in calm bull markets. Including the 2 weak
pairs (ALL 5-pair) gives full Sharpe 0.36 / OOS 0.52 / 3-5 folds positive —
weaker level, same shape, so the result is *robust to pair choice* even if
unimpressive.

**Parameter stability (PRIMARY Sharpe, lookback × z_window):**

| lookback ↓ \ z_window → | 20 | 30 | 45 |
|---|---|---|---|
| 60 | 0.54 | 0.21 | 0.11 |
| 90 | 0.39 | **0.51** | 0.36 |
| 120 | 0.28 | 0.40 | 0.61 |

min 0.11 / mean 0.38 / max 0.61 → **spread = 133% of mean. Fails the ≤30%
stability bar.** Every cell is positive (it never loses across the grid), but
Sharpe is clearly parameter-sensitive. **Criterion #1 is not met.**

## 6. Regime breakdown & correlation (the actual case for acceptance)

**Regime breakdown (PRIMARY, full sample):**

| regime | Sharpe | total ret | maxDD |
|--------|--------|-----------|-------|
| 2005-07 pre-GFC bull | −0.09 | −0.7% | −2.6% |
| **2007-09 GFC crash** | **+1.02** | **+20.9%** | −8.2% |
| 2009-14 QE recovery | +0.29 | +5.9% | −7.3% |
| **2015-16 selloff/vol** | **+1.46** | **+10.9%** | −3.6% |
| 2016-17 low-vol bull | −0.83 | −2.9% | −3.8% |

Textbook stat-arb convexity: strong when spreads dislocate and revert (crises,
vol spikes), mild bleed in trending calm. **Criterion #3 met** with a clean
economic story.

**Daily-return correlation vs existing strategies (same panel):**

|            | CointPairs | CSMom | TrendFollow | RiskParity | EW B&H |
|------------|-----------|-------|-------------|-----------|--------|
| **CointPairs** | 1.00 | **0.08** | **−0.14** | **0.20** | **0.18** |
| CSMomentum | 0.08 | 1.00 | 0.69 | 0.87 | 0.87 |
| TrendFollow | −0.14 | 0.69 | 1.00 | 0.61 | 0.62 |
| RiskParity | 0.20 | 0.87 | 0.61 | 1.00 | 0.99 |
| EW B&H | 0.18 | 0.87 | 0.62 | 0.99 | 1.00 |

**Criterion #2 met strongly.** Every existing strategy is 0.6–0.99 correlated
with the others (one beta cluster); CointPairs sits at 0.08 / −0.14 / 0.20 /
0.18 — genuinely orthogonal. A profitable, uncorrelated sleeve that returns
+21% during the GFC while the long-biased book bleeds is exactly the
diversification value criterion #2 is meant to reward.

## 7. Crypto cross-check (robustness only — NOT an acceptance anchor)

BTC/ETH, 2018-01 → 2026-05, 10 bps/side: β 0.80, **ADF t −1.37, half-life
587 d** (not cointegrated). Full Sharpe **−0.66, MaxDD −73%**; OOS Sharpe +0.13.
The strategy **fails on crypto** because BTC/ETH is a trending, non-mean-
reverting ratio (ETH/BTC fell structurally), and the short leg compounds against
you. This is a *useful negative result*: it confirms the task's market-selection
discipline — a crypto-only validation would have been misleading in the opposite
direction here, and the equity edge does not transplant to a non-cointegrated
crypto pair.

## 8. Limitations

1. **Standalone Sharpe is modest (~0.5) and parameter-sensitive** (grid spread
   133%). Not a core strategy; only a diversifier. Criterion #1 fails.
2. **Edge is regime-concentrated** (2/5 expanding folds positive). It hedges
   dislocations, not all weather.
3. **Weak full-sample cointegration** — relies on rolling/short-horizon
   reversion, not a stable cointegrating vector.
4. **Data ends 2017-11-10** (sandbox can't reach recent equity data). The
   2020-2025 regimes the task names are untested; 2008/2011/2015-16 are the
   regimes actually covered.
5. **No borrow cost / short-availability modeling.** The short leg assumes
   frictionless shorting beyond the 5 bps trade fee; real equity shorting adds
   borrow fees that would shave the already-thin standalone return.
6. **Survivorship**: the static-universe mirror only contains names listed as
   of 2017. Fine for fixed surviving pairs (KO, PEP, JPM…), but a broader
   cross-sectional version would need point-in-time membership.

## 9. Next steps

- Re-run on 2018-2025 once a recent equity source is reachable (allowlist
  `stooq`/Tiingo, or a DuckDB-ingested vendor) to test the named regimes and
  COVID/2022.
- Add an online cointegration gate (rolling ADF / Johansen via statsmodels —
  currently unavailable) so the strategy stands down when a pair decoheres,
  which should lift the calm-market bleed.
- Vol-target each pair to equalize risk contribution; size the whole sleeve to
  a small book weight (the diversification, not the return, is the point).
- Borrow-cost model for the short leg before any live use.
