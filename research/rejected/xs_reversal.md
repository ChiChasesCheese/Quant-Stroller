# XSReversal — cross-sectional short-term reversal on G10 FX

**Author**: `agent/research-2026-05-21-xs-reversal-fx`
**Status**: rejected — fails all three acceptance criteria at literature-anchored
defaults on the primary traditional-market panel (G10 FX vs USD, 2019–2026).

This note documents what was tried, why it didn't work, and the specific
conditions under which the strategy is worth re-attempting. The code
(`src/quant/strategy/xs_reversal.py`) and unit tests
(`tests/test_xs_reversal.py`) are retained because:

  - the implementation is clean and the 12 unit tests pin down a useful
    contract for any future cross-sectional reversal variant;
  - the failure modes documented below are concrete and the next agent can
    revisit with a wider universe or a regime overlay without re-implementing
    the primitive.

## 1 · Selection rationale

The repository, prior to this round, ships 12 portfolio/single-asset
strategies. Eleven of them are procyclical — cs_momentum,
topk_momentum_rp, momentum_tilted_rp, dual_momentum,
dual_momentum_v2, regime, risk_parity (passive), trend_following,
sma_crossover, universal_rp, topk_momentum_rp, grid. The only
counter-trend strategy is `bb_reversion`, which is a *single-asset* mean
reversion conditioned on a long-term SMA filter. Two structural gaps were
identified:

  1. No **cross-sectional** (relative-among-basket-members) mean reversion;
  2. No **multi-asset short-horizon** counter-trend signal.

This strategy was designed to fill both gaps simultaneously, on the only
multi-asset traditional-market panel reachable from the sandbox: G10 FX
vs USD daily, sourced from `datasets/exchange-rates` (Fed H.10 series)
via `raw.githubusercontent.com`.

The literature anchor for short-horizon cross-sectional reversal:

  - Jegadeesh (1990), *Evidence of Predictable Behavior of Security
    Returns*, 1-month reversal on US stocks.
  - Lehmann (1990), *Fads, Martingales, and Market Efficiency*, weekly
    reversal across NYSE/AMEX (5-trading-day formation).
  - Lo & MacKinlay (1990) decomposition showing cross-sectional
    dispersion as the dominant component of contrarian profits.
  - Menkhoff-Sarno-Schmeling-Schrimpf (2012), G10 FX evidence: short-term
    (1–5 day) reversal coexists with 6–12 month momentum.

## 2 · Strategy formulation

For wide close panel `C[t, i]` (rows: timestamps, columns: assets):

```
r_i[t] = log(C[t, i] / C[t - L, i])             # past-L log return
mu_t   = mean_i r_i[t]                          # cross-sectional mean
sig_t  = std_i  r_i[t]                          # cross-sectional std
z_i[t] = (r_i[t] - mu_t) / sig_t                # z-score across cross-section
selected_i[t] = (rank_i[t] <= K)                # bottom-K by z
```

Within the selected set, weights are sized by inverse realized volatility
(20-day window, Frazzini-Pedersen-style), summed to `target_gross = 1.0`,
and held flat between rebalance bars (gating every `holding_period`).

Defaults pinned a priori (not tuned):

| Parameter        | Default | Source                                       |
|------------------|---------|----------------------------------------------|
| `lookback`       | 5       | Lehmann (1990) weekly formation              |
| `top_k`          | 3       | 1/3 of a 9-pair basket — conservative        |
| `holding_period` | 5       | weekly rebalance, matches formation length   |
| `weighting`      | inverse_vol | Frazzini-Pedersen (2014)                 |
| `vol_window`     | 20      | one trading month                            |

## 3 · Validation setup

- **Universe (primary)**: G10 FX vs USD — AUD, CAD, CHF, EUR, GBP, JPY,
  NOK, NZD, SEK. 9 pairs, daily, 2019-01-02 → 2026-05-15 (1,842 bars).
  Source: Fed H.10 (`datasets/exchange-rates`), inverted to USD-per-foreign
  so a rising series means foreign appreciation.
- **Universe (supplemental)**: BTC + ETH, 2019-01 → 2026-05, from
  `coinmetrics/data`. **By task discipline, crypto cannot decide
  accept/reject** — it is reported below purely as supplemental evidence.
- **Costs**: 2 bps per side on FX, 10 bps on crypto.
- **OOS protocol**: 70/30 train/test plus 5-fold expanding walk-forward
  on the post-40 %-burn-in tail. Strategy parameters are fixed BEFORE
  the test sample is consulted.

## 4 · Headline results (FX, primary)

| Metric                          | Value     |
|---------------------------------|-----------|
| Full-sample Sharpe              | **−0.20** |
| OOS 70/30 Sharpe                | **+0.13** |
| Walk-forward median Sharpe      | **−0.15** |
| Walk-forward folds with Sharpe > 0 | 2 / 5   |
| Max drawdown (full sample)      | −27.9 %   |
| Total return                    | −13.2 %   |
| CAGR                            | −1.9 %    |

| Acceptance criterion (must hold ≥ 1 on FX)                            | Result |
|-----------------------------------------------------------------------|--------|
| (1) OOS Sharpe ≥ 1.0 + MaxDD ≤ 30 % + parameter stability             | ❌     |
| (2) Equity-curve correlation vs existing strategies < 0.4             | ❌     |
| (3) Strong regime sub-period + clean economic story                   | ❌     |

## 5 · Why it failed — diagnosis

### 5.1 Regime decomposition

| Regime         | Bars | Sharpe | CAGR    | Max DD  |
|----------------|-----:|-------:|--------:|--------:|
| 2019           |  249 |  +0.26 |  +1.1 % |  −6.0 % |
| 2020-COVID     |  250 |  +0.68 |  +6.3 % | −14.0 % |
| 2021-bull      |  249 |  −1.15 |  −7.3 % |  −9.9 % |
| 2022-bear      |  250 |  −0.96 | −10.1 % | −22.2 % |
| 2023-recovery  |  249 |  −0.07 |  −0.9 % |  −8.5 % |
| 2024-2025      |  501 |  +0.08 |  +0.3 % |  −9.1 % |
| 2026-YTD       |   94 |  −0.16 |  −1.2 % |  −3.7 % |

The strategy is **profitable only in 2019 and 2020-COVID** (high realized
vol, mean-reverting micro-regimes) and **bleeds in every
strong-directional regime** (2021 USD weakness, 2022 USD strength,
2023 normalization). This is the classic failure mode of naive
cross-sectional reversal applied to a highly correlated, single-factor-
dominated universe: when one factor (USD strength) is moving the entire
basket together, the cross-sectional "noise" the strategy ranks on is
actually persistent factor exposure that mean-reverts only over months,
not days.

### 5.2 Per-pair contribution (full sample)

| Pair | Contribution |
|------|-------------:|
| SEK  | +4.8 % |
| EUR  | +3.8 % |
| CHF  | +3.1 % |
| NOK  | +1.6 % |
| AUD  | −0.4 % |
| CAD  | −2.6 % |
| GBP  | −3.1 % |
| NZD  | −3.1 % |
| JPY  | **−5.7 %** |

JPY contributes nearly half of the total loss, driven by the 2022–2024
unidirectional yen depreciation (BoJ holdouts vs. global tightening). A
cross-sectional reversal repeatedly bought JPY as it kept falling.
This is not a small-N noise — it is a structural inability of the strategy
to recognize a multi-year trend in a single basket member as anything
other than "an opportunity to dip-buy."

### 5.3 Correlation matrix (daily returns, FX panel)

|                  | trend_following | cs_momentum | risk_parity | xs_reversal |
|------------------|----------------:|------------:|------------:|------------:|
| trend_following  | 1.00            | 0.73        | 0.69        | 0.57        |
| cs_momentum      | 0.73            | 1.00        | 0.90        | 0.78        |
| risk_parity      | 0.69            | 0.90        | 1.00        | **0.91**    |
| **xs_reversal**  | 0.57            | 0.78        | 0.91        | 1.00        |

Correlation against `risk_parity` is **0.91**. The structural cause:
`inverse_vol` weighting inside a small (9-pair) basket where the selected
subset rotates slowly means the strategy effectively *is* an inverse-vol
basket most of the time, with a slow rotation overlay. This destroys the
diversification value entirely — criterion 2 (the strategy's stated
fall-back justification) fails by a wide margin.

### 5.4 Parameter stability grid (OOS half, 2024-03 → 2026-05)

OOS Sharpe at `top_k=3`, `weighting=inverse_vol`:

| lookback \ hold | 1     | 5     | 10    |
|----------------:|------:|------:|------:|
| 3               | −0.01 | +0.16 | +0.16 |
| 5 (default)     | +0.20 | +0.13 | +0.03 |
| 7               | +0.33 | +0.37 | +0.32 |
| 10              | +0.49 | **+0.73** | +0.52 |

The default's neighborhood is **flat-to-mildly-positive on the OOS
half**, but the global grid maximum (lookback=10) is +0.73 — a 0.60-Sharpe
gap to default. Reporting +0.73 as the "headline OOS Sharpe" would be
in-sample tuning on the OOS window itself (the very thing the task
discipline forbids), so we report the default and call this what it is:
**evidence of parameter instability**, not a license to publish the grid
maximum.

The pattern *across* the grid is worth noting for any retry: longer
lookbacks (7–10 days, i.e. ~2 calendar weeks) deliver positive OOS
Sharpe consistently. This is the medium-horizon reversal range, not
the 1-week range Lehmann documented for equities. It is mildly
supported in FX by Menkhoff-Sarno et al. (2012) but cannot be claimed
as a literature *prior* — only as a research finding.

## 6 · Supplemental: crypto results (BTC + ETH, NOT a basis for acceptance)

For completeness, the same defaults applied to a 2-pair BTC+ETH basket
(top_k=1 to keep ≥1 cash on average) over 2019-01 → 2026-05 with 10 bps
costs:

| Regime         | Bars | Sharpe | CAGR    | Max DD  |
|----------------|-----:|-------:|--------:|--------:|
| 2019           |  365 |  +0.80 |  +37.6 % | −68.8 % |
| 2020-COVID     |  366 |  +2.10 | +309.5 % | −56.6 % |
| 2021-bull      |  365 |  +1.35 | +125.9 % | −57.4 % |
| 2022-bear      |  365 |  −1.28 |  −73.0 % | −76.0 % |
| 2023-recovery  |  365 |  +1.80 | +104.6 % | −28.5 % |
| 2024-2025      |  731 |  +0.67 |  +25.5 % | −55.1 % |
| 2026-YTD       |  139 |  −0.75 |  −46.4 % | −37.9 % |

Full-sample crypto Sharpe is **+0.79** with Max DD **−83.4 %**. Per task
discipline (the BTC rocket-ship survivorship-bias problem), this is
*not* acceptance evidence. It is, however, plausible that the
strategy's relative-reversal logic gets cleaner signal on assets with
larger idiosyncratic dispersion than G10 FX provides. The crypto MaxDD
is also far above the 30 % cap regardless.

## 7 · When this is worth re-attempting

The failure modes above are not "the strategy idea is wrong" — they are
"the FX G10 panel is too narrow and too factor-correlated to express this
idea." Specific conditions under which a retry is warranted:

1. **Wider universe (≥ 20 instruments) with lower mean correlation.** US
   single-stock OHLC for 30+ S&P names, or a global FX panel including
   EM currencies (BRL, MXN, ZAR, KRW, etc., which the
   `datasets/exchange-rates` source already provides — 22 countries
   total). The cross-section size matters: at N=9, the bottom-3
   selection often degenerates into "the 3 worst performers of the
   USD-strength factor."

2. **Long-short / leverage support.** The current `PortfolioStrategy` ABC
   bans short positions and leverage. A long-short cross-sectional
   reversal (long bottom-K, short top-K, with vol-targeted gross < 2x)
   is the academically standard form of the strategy. Adding leverage
   support to `PortfolioEngine` is a low-risk extension.

3. **Regime overlay.** The strategy is profitable in high-vol,
   mean-reverting regimes (2019, 2020-COVID) and disastrous in
   strongly-trending regimes (2021, 2022). A simple realized-vol or
   ADF-stationarity filter that disables the strategy in
   strongly-trending windows would likely lift the OOS Sharpe to
   passing levels. This is academically standard (Daniel-Moskowitz 2016
   "Momentum Crashes" applies the inverse logic to the momentum side).

4. **Pair-relative trading.** Instead of long-only baskets against USD,
   trade cross-rates (EUR/GBP, EUR/JPY, etc.) where the USD-strength
   common factor is differenced out. This is closer to classical statarb
   pairs trading and avoids the single-factor problem entirely. The
   `datasets/exchange-rates` data supports this — just construct
   ratios.

5. **Higher-frequency data.** Daily reversal is empirically weakest on
   FX (lots of intra-day liquidity providers absorb daily shocks);
   intraday H1 or M30 data should show stronger reversal. The current
   sandbox does not provide intraday FX OHLC.

## 8 · What gets shipped

  - `src/quant/strategy/xs_reversal.py` — implementation, retained as
    infrastructure for future cross-sectional reversal variants.
  - `tests/test_xs_reversal.py` — 12 unit tests pinning the contract:
    construction validation, output shape/alignment, NaN tolerance,
    hand-built loser-selection check, inverse-vol weighting check,
    causality (truncation invariance), holding-period gating,
    eligibility under partial history. These should pass for any future
    variant that preserves the cross-sectional reversal interface.
  - `research/data_loader.py` — extended with a `fetch_fx_panel()`
    helper and a `G10_FX` country→ticker map, both of which are
    immediately reusable by the next agent without re-implementing
    Fed H.10 ingestion.
  - `research/xs_reversal_backtest.py` — full validation harness
    (walk-forward, regime breakdown, parameter grid, correlation
    matrix). Reusable.
  - `research/rejected/xs_reversal.md` — this note.

Branch: `agent/research-2026-05-21-xs-reversal-fx`. Pushed; no PR.

## 9 · Bottlenecks observed (for future-round triage)

- The cross-sectional reversal idea is fundamentally a *wide-universe*
  strategy. Without ≥ 20 instruments, the N=9 G10 panel is too narrow
  to express it. **Equity OHLC access remains the binding infrastructure
  gap**, as already documented in `research/meta/2026-05-07-bottlenecks.md`.
- The `PortfolioStrategy` ABC's long-only constraint forces the
  strategy into a strictly less-powerful form than its literature
  counterpart. A `LongShortStrategy` ABC supporting weights in
  `[-1, +1]` with gross-leverage cap would unblock not just this
  strategy but FX carry, pairs trading, and the classic AQR
  long-short factor family.
