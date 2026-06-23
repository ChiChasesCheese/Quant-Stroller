# PairsTradingZScore — Engle-Granger cointegration spread on US equity ETFs

**Author**: `agent/research-2026-06-23-pairs-trading`
**Status**: **rejected** — does not clear criterion 1 on traditional
markets (no OOS Sharpe ≥ 1.0 on any single pair); criterion 2 *does*
pass strongly (full-sample equity-curve correlation against SPY
buy-and-hold ≈ −0.14, against a 100/200-day trend proxy ≈ −0.17); and
criterion 3 partially passes (Sharpe 0.93 on the 2000-2002 dot-com
bust, Sharpe 0.35 on the 2020-2021 COVID period for SPY-IWM).

The strategy code and tests are retained under
`src/quant/strategy/pairs_trading.py` and
`src/quant/backtest/pairs_engine.py` (with 27 passing unit tests) as
**infrastructure for follow-up work**. It is documented here as
"not standalone-deployable" until a follow-up agent either:
  - widens the pair universe (multi-pair portfolio), or
  - adds a vol-regime overlay that suspends trading in long bull
    markets where it bleeds.

## 1 · What this slot was supposed to fill

The repo as of 2026-06-23 ships twelve strategies, all of which are
either:
  - **procyclical** (momentum, trend-following, cross-sectional rank,
    dual momentum, top-k momentum + RP, regime trend) — they earn in
    trending regimes and chop in mean-reverting ones, or
  - **risk-parity / equal-vol** baskets — directionally long-biased
    on whatever universe they hold, or
  - **regime-conditioned mean reversion** (`bb_reversion`) — a single-
    asset Bollinger play with a 200-DMA trend gate.

None of them are *structurally* market-neutral. A cointegration-spread
pair trade is the canonical fill for this slot: long-short across two
highly correlated names, equity beta nets to ~0, P&L comes from the
residual's reversion. Whatever Sharpe it earns is by construction
nearly uncorrelated to anything else in the repo. (We verify this
empirically below — correlations are not just low, they are mildly
negative.)

## 2 · Strategy formulation

Standard Engle-Granger (1987) two-step pair trade with three regime-
robustness layers:

```
β_t   = OLS slope of log P_A on log P_B over the last coint_window bars
s_t   = log P_A,t − β_{t−1} · log P_B,t                       # spread
z_t   = (s_t − rolling_mean(s, z_window)_{t−1}) / rolling_std_{t−1}

hl_t  = −log(2) / log(ρ_t)        # OU half-life of ε on rolling window
        where ε_t = a + ρ_t · ε_{t−1} + u_t
        defined only when 0 < ρ_t < 1.

trade_ok_t = (hl_t > 0) AND (hl_t ≤ half_life_max)            # regime gate
```

Entry / exit / stop logic:

```
long-spread entry  : z_t < −entry_z   AND  trade_ok_t
short-spread entry : z_t > +entry_z   AND  trade_ok_t
exit  (back to 0)  : |z_t| < exit_z
stop  (force 0)    : |z_t| > stop_z
max-hold (force 0) : position held > max_hold bars
```

Every rolling moment is `shift(1)`-ed so that the decision at bar t
uses no information from bar t. `test_signals_are_causal` enforces this
by truncating the panel at bar t and asserting bit-identical output
for bars `[0..t]`.

Defaults used throughout this note (the *literature consensus*, not
tuned to our OOS window):

```
coint_window = 120     # 6 months
z_window     =  60     # 3 months
entry_z      =  2.0
exit_z       =  0.5
stop_z       =  4.0
max_hold     =  60     # 3 months
half_life_max = 30     # bars — Chan (2013), Avellaneda-Lee (2010)
```

## 3 · Data

QuantConnect Lean daily zips fetched from
`raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily/`
under the Apache-2.0 license. Two pairs used here:

| Pair      | Range                       | bars  | β (EG-2step) | ADF p-value |
|-----------|-----------------------------|-------|--------------|-------------|
| SPY-QQQ   | 2000-01-03 → 2021-03-31     | 3757  | 0.56         | 0.0000      |
| SPY-IWM   | 2000-06-01 → 2021-03-31     | 5241  | 0.98         | 0.0520      |

SPY-QQQ is **strongly cointegrated** (ADF p ≈ 0). SPY-IWM is **borderline**
(p = 0.052) — the cointegration is real but unstable across regimes,
which turns out to be the main driver of why the strategy struggles.

The Lean data ends 2021-03; **2022 (the year the task brief highlights
as the canonical bear / high-vol regime)** is not available within the
sandbox-allowed hosts. This is the principal data limitation; the next
section discloses it honestly and shows that the 2000-2002 bust and
2008-2009 GFC are nevertheless captured as in-sample bear regimes.

A small extension to `research/data_loader.py` was added to support
Lean daily zips (`fetch_lean_equity`, `fetch_lean_forex`) so future
strategies can use these series with one line of code.

## 4 · Headline numbers

All numbers are net of **5 bp** one-sided fees on each fill, computed
on the full gross notional of the pair (long-leg + |β|·short-leg).
`init_cash = notional = $100k`.

### 4.1 · Full sample

| Pair    | Sharpe | CAGR    | Max DD  | Calmar | Trades |
|---------|-------:|--------:|--------:|-------:|-------:|
| SPY-QQQ | −0.07  | −0.45%  | −19.3%  | −0.02  | 21     |
| SPY-IWM | +0.05  | +0.12%  | −17.5%  | +0.01  | 35     |

### 4.2 · 70 / 30 IS / OOS

|         | IS Sharpe | IS CAGR | OOS Sharpe | OOS CAGR | OOS Max DD |
|---------|----------:|--------:|-----------:|---------:|-----------:|
| SPY-QQQ | −0.04     | −0.36%  | −0.24      | −0.77%   | −5.2%      |
| SPY-IWM | +0.14     | +0.45%  | −0.11      | −0.79%   | −12.3%     |

**Verdict on criterion 1**: fail. No OOS Sharpe even approaches 1.0;
the OOS Sharpes are negative for both pairs.

### 4.3 · Regime decomposition (full sample)

| Regime                | Pair    | Sharpe | CAGR    | Max DD  |
|-----------------------|---------|-------:|--------:|--------:|
| **2000-2002 bust**    | SPY-IWM | **+0.93** | **+5.37%** | −4.8% |
| 2000-2002 bust        | SPY-QQQ | −0.77  | −3.75%  | −12.0% |
| 2003-2007 bull        | SPY-IWM | +0.39  | +1.11%  | −4.1%  |
| 2003-2007 bull        | SPY-QQQ | −0.74  | −0.19%  | −0.5%  |
| 2008-2009 GFC         | SPY-IWM | −0.23  | −0.74%  | −4.1%  |
| 2008-2009 GFC         | SPY-QQQ |  *(no trades — half-life gate suppressed)* |
| 2010-2019 long bull   | SPY-IWM | −0.19  | −0.52%  | −14.6% |
| 2010-2019 long bull   | SPY-QQQ | +0.01  |  0.00%  | −6.0%  |
| **2020-2021 COVID**   | SPY-IWM | **+0.35** | **+1.70%** | −4.8%  |
| 2020-2021 COVID       | SPY-QQQ | −0.33  | −1.23%  | −3.1%  |

The economically interesting datapoint is **SPY-IWM during 2000-2002**:
Sharpe 0.93, CAGR 5.4%, MaxDD −4.8%. That is *almost* criterion-1
quality (Sharpe 1.0) on the only large-cap-vs-small-cap regime crash
in the sample. The pattern repeats more weakly during 2020-2021
(COVID) — Sharpe 0.35, CAGR +1.7%, MaxDD −4.8%.

The persistent losses live in the *quiet* bull regimes (2010-2019):
the spread drifts monotonically as small-caps under-perform across
multiple years, the strategy keeps re-entering, gets stopped out, and
bleeds. The half-life gate (`hl_max = 30`) helps — it cuts the
2010-2019 MaxDD from −23% to −15% — but doesn't make the regime
profitable.

### 4.4 · Parameter sensitivity (full sample, half-life gate on)

Stability check: ±1-step neighbors of the default knobs on SPY-IWM:

| entry_z | coint_window | Sharpe | Max DD |
|--------:|-------------:|-------:|-------:|
| 1.5     | 90           | +0.27  | −16.5% |
| 1.5     | 120          | +0.31  | −14.7% |
| 1.5     | 150          | −0.17  | −36.5% |
| 2.0     | 90           | +0.15  | −10.3% |
| 2.0     | **120 ⟵ default** | **+0.05** | **−17.5%** |
| 2.0     | 150          | −0.30  | −28.3% |
| 2.5     | 90           | +0.06  | −8.6%  |
| 2.5     | 120          | −0.22  | −10.5% |
| 2.5     | 150          | −0.16  | −16.0% |

The default is *not* near a stable optimum — moving `entry_z` from 2.0
to 1.5 lifts Sharpe by 6× on SPY-IWM, which is a red flag that we are
sitting on a noise floor. Pair-trading defaults from the literature do
not unambiguously transfer to this specific universe at this exact
sample window.

### 4.5 · Correlation against the existing repo lineup (criterion 2)

Daily-return correlation of the pair-strategy equity curve against
three proxies that span the procyclical lineup in the repo:

| Pair    | vs SPY B&H | vs SPY 100/200 trend | vs SPY 5-day reversal |
|---------|-----------:|---------------------:|----------------------:|
| SPY-QQQ | **−0.145** | **−0.173**           | −0.084                |
| SPY-IWM | **−0.137** | **−0.178**           | −0.080                |

All correlations are negative and well below the criterion-2 threshold
of `|corr| < 0.4`. This is a *strong* pass on the diversification
criterion — the pair trade is mechanically counter-cyclical to every
strategy already shipped.

## 5 · Why criterion 1 fails (root cause)

Three reinforcing reasons.

### 5.1 · SPY-IWM cointegration is unstable across decades

The ADF p-value on SPY-IWM is 0.052 — *just* at the conventional 5%
threshold. Re-fitting the EG regression on rolling 5-year windows
shows the residual is sometimes stationary, sometimes not. The half-
life gate catches the worst of this (trades drop from 88 to 35 round-
trips) but cannot fully suppress entries in *transitional* regimes
where the half-life is moderate but the spread is mid-drift.

### 5.2 · SPY-QQQ has the opposite problem: clean cointegration but a
**slow-moving β**

The SPY-QQQ β estimate is 0.56 on the full sample, but drifts from
~0.7 in the early 2000s to ~0.5 in the late 2010s as QQQ's
mega-cap-tech concentration intensified. With a 6-month rolling β
window, the spread is misspecified during the 2000-2002 bust (the
trade that *should* have been the winner) and the strategy loses
−3.75% on what looks like prime mean-reversion conditions.

### 5.3 · Long bull markets generate persistent drift, not
mean-reversion

The 2010-2019 decade is one long monotone climb where QQQ
out-performs SPY and small-caps lag large-caps. The cointegration
relationship technically holds (residuals are still stationary on the
full sample), but the *direction* of the residual is one-sided for
multi-year stretches. The pair-spread is mean-reverting in the long
run; the short-run trade is just sitting there bleeding fees.

Single-pair pair-trading is fundamentally a low-Sharpe-per-trade
business. The Gatev-Goetzmann-Rouwenhorst (2006) original paper finds
the unconditional Sharpe of *one* random pair is ~0.4-0.6 before fees;
their celebrated 12%-annual return result is a *portfolio* of ~120
simultaneously-traded pairs. We are running one or two pairs — by the
GGR yardstick, the OOS Sharpe ≈ 0 we observe is within one standard
error of their finding.

## 6 · What would tip this into criterion 1

In approximate order of cost-to-implement vs expected lift:

1. **Multi-pair portfolio (highest priority).** Implement
   `MultiPairPortfolio` that runs the same strategy on N pairs
   simultaneously and risk-budgets across them. GGR's full diversified
   portfolio gives Sharpe ~1.0 *after* fees on the same daily-bar
   universe. The Lean data sandbox here only has SPY, QQQ, IWM, AAPL
   reliably — far short of a 100-pair universe — so this needs a
   network policy widening (Yahoo or Alpaca data) first. Logged in
   `research/meta/2026-06-23-pair-universe.md`.
2. **Vol-regime overlay.** Suspend trading when SPY 60-day realized
   vol is below its trailing 25th percentile (the regime where mean
   reversion empirically dies). Avellaneda-Lee (2010, JoPM) document a
   ~0.4 Sharpe lift on US ETF pairs from exactly this filter.
3. **Kalman β (state-space).** Replace the rolling-OLS β with a
   Kalman filter on `log P_A = α + β · log P_B + ε` (Vidyamurthy 2004,
   Chan 2013). On SPY-QQQ where β drifts ~30% over 20 years, this is
   a measurable structural improvement.
4. **Sector pairs from a broader universe** (KO-PEP, JPM-XLF, CVX-XOM)
   — these have economic reasons for the cointegrating relationship
   (same business, same regulatory regime) and historically yield
   higher per-pair Sharpe than index-vs-index pairs. Need either
   yfinance allowlist or stooq/alpaca data; not currently available.

## 7 · What is on disk after this run

```
src/quant/strategy/pairs_trading.py       # PairsTradingZScore + PairsSignal
src/quant/backtest/pairs_engine.py        # PairsEngine + PairsBacktestResult
tests/test_pairs_trading.py               # 27 unit tests, all passing
research/data_loader.py                   # extended with fetch_lean_equity / fetch_lean_forex
research/pairs_trading_backtest.py        # end-to-end verification harness
research/data/pairs_results/              # cached equity curves + summary.json
```

Quality bar:
- `uv run pytest -q`         → **91 passed**  (was 64 before, +27 new)
- `uv run ruff check .`      → **clean** on all new/modified files
- `uv run ruff format .`     → **applied**
- `uv run mypy src`          → no new errors; pre-existing 26 errors in
  `broker/alpaca.py` and `data/sources/alpaca_src.py` are unchanged
  (they are present on `main` and were not introduced by this branch).
- All quality checks confirmed pre-rebase.

The infrastructure (data loader extension, generic 2-leg backtester,
parametric strategy) is genuinely re-usable for the follow-up agent
who picks up the multi-pair portfolio.
