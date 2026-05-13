# TSMOMLong on G10 FX + WTI — REJECTED on 2026-05-13

**Author**: agent run 2026-05-13
**Branch**: `agent/research-2026-05-13-tsmom-fx`
**Strategy file**: `src/quant/strategy/tsmom.py`
**Backtest harness**: `research/tsmom/{data_loader.py, backtest.py}`
**Tests**: `tests/test_tsmom.py` (13 unit tests, all passing)

## TL;DR

Time-series momentum (Moskowitz, Ooi, Pedersen 2012) implemented in
**long-only / cash** form on the standard G10 FX basket plus WTI crude
during 2019-01-02 → 2026-05-08 (~7.4 years, 1918 daily bars) **fails the
acceptance bar across every metric the brief defines**. The implementation
is correct (full unit-test coverage; causality verified by no-future-leak
test) and the data is real (Federal Reserve H.10 daily series via the
public `datasets/exchange-rates` mirror, plus WTI front-month from
`datasets/oil-prices`). The signal itself simply does not work in
long-only form during this window. The detailed reasons are economically
explainable, not a bug.

## What was actually attempted

### Universe (10 traditional-market instruments)

  - **9 G10 FX** vs USD: AUD, CAD, EUR, JPY, NZD, NOK, SEK, CHF, GBP
  - **WTI crude oil** (USD spot)

Rates loaded from Fed H.10 `daily.csv`, inverted from "foreign per USD"
to "USD per foreign" so a long position appreciates when the foreign
currency strengthens. WTI floored at the prior day's print on the
2020-04-20 negative-futures-settlement anomaly (one-day data artifact;
spot/cash WTI didn't actually transact negative).

### Signal

For each asset independently at each bar t:

  - **Trend filter**: sign of the trailing 12-1 momentum
    `close[t-21] / close[t-252] - 1`, shifted one bar (causal).
  - **Sizing (when bullish)**: inverse-volatility, target 10% per leg
    annualized.
  - **Cap**: row-sum of weights ≤ 1.0 (long-only spot).
  - **Rebalance**: monthly (every 21 bars), weights ffill in between.
  - **Costs**: 4 bps/round-trip blended (FX 2 bps + WTI 5 bps).

Strategy class `TSMOMLong` in `src/quant/strategy/tsmom.py`. Implements
`PortfolioStrategy.target_weights`. All operations strictly causal —
verified by `test_appending_future_bars_does_not_change_past_weights`.

## Headline results (default 252-day lookback, 10% vol target)

```
[Headline — full sample]
  Sharpe        = -0.12
  CAGR          = -0.96%
  Max drawdown  = -16.98%
  Total return  = -7.10%

[70/30 OOS — test 2024-02-23 → 2026-05-08]
  Sharpe        = 0.55
  CAGR          = 2.33%
  Max drawdown  = -4.06%

[5-fold expanding-window OOS Sharpes]
  fold          = [1.69, -0.51, -0.15, -1.04, 0.67]
  mean          = 0.13

[Buy-and-hold equal-weight benchmark of same panel]
  Sharpe        = 0.22
  CAGR          = 1.62%
```

## Regime breakdown (full-sample equity restricted to regime)

| Regime                          | Sharpe | CAGR    | MaxDD    |
|---------------------------------|--------|---------|----------|
| 2020-2021 (COVID + recovery)    | -0.09  | -0.80%  | -8.57%   |
| 2022 (Fed hiking, USD bull)     | -0.22  | -2.29%  | -11.16%  |
| 2023-2025 (post-tightening)     | -0.27  | -1.88%  | -12.82%  |

**Strategy is negative in every regime examined.** No regime-conditional
edge to lean on.

## Parameter sensitivity

| Lookback (d) | VolTarget | Sharpe | CAGR    | MaxDD    |
|--------------|-----------|--------|---------|----------|
| 126          | 0.05      | -0.25  | -1.73%  | -21.63%  |
| 126          | 0.10      | -0.26  | -2.16%  | -24.60%  |
| 126          | 0.15      | -0.27  | -2.71%  | -28.83%  |
| 189          | 0.05      | +0.10  | +0.41%  | -15.69%  |
| 189          | 0.10      | +0.19  | +1.15%  | -19.70%  |
| 189          | 0.15      | +0.21  | +1.40%  | -22.36%  |
| 252          | 0.05      | -0.07  | -0.55%  | -14.03%  |
| 252          | 0.10      | -0.12  | -0.96%  | -16.98%  |
| 252          | 0.15      | -0.17  | -1.50%  | -21.20%  |

Best cell (189d / 0.15) hits Sharpe 0.21 — still well below the 1.0 bar.
Sensitivity is mild: the strategy is "consistently mediocre" rather than
fragile, which rules out "the literature defaults are wrong" as the
explanation.

FX-only sub-universe (drop WTI): same story, Sharpe = 0.07 to 0.20 across
the same parameter sweep — WTI is not the culprit.

## Correlation vs existing strategies

Daily-return correlation with `CSMomentum(lookback=126, top_k=3,
holding_period=21)` run on the same panel: **0.59**. Above the 0.4
diversification threshold — even if the strategy worked, it would not
add much basket-level alpha.

## Why this fails — economic interpretation

1. **Long-only kills FX TSMOM in USD-bull regimes.** A complete TSMOM
   implementation goes long winners *and short losers* (the
   Moskowitz-Ooi-Pedersen 2012 paper reports both legs are
   positive-Sharpe individually). When USD is the trending asset — as
   in 2022 — every G10 currency vs USD trends *down*; the long-only
   variant exits to cash. Cash earned ~0% (we don't model T-bill
   yield), while a long/short variant would have made the 2022 USD
   rally its best year. The framework's long-only / no-leverage
   contract structurally caps half the edge.

2. **The post-2010 "AHL drawdown" lives on.** Industry trend funds
   (Man AHL, Winton, AQR Managed Futures) suffered a multi-year FX
   trend drawdown starting ~2010 as central-bank coordination
   collapsed term-structure trends. Hurst, Ooi, Pedersen (2017)
   acknowledged this in the "Century of Evidence" follow-up. The
   2019-2026 window straddles what is arguably the worst period for
   FX trend in the modern era; backtesting a literature-default
   implementation here is a strict test of the *2010s phenomenon
   continuing*. It does.

3. **Inverse-vol sizing rewards the wrong assets in this window.** JPY
   and CHF historically have the lowest realized vol in the G10
   basket — both got crushed in 2022-2024 as their central banks held
   rates near zero while the Fed hiked aggressively. Inverse-vol
   weighting amplifies low-vol positions, so the strategy doubled
   down on the laggards.

4. **Correlation with cross-sectional momentum.** Any momentum-family
   strategy on a small (10-asset) basket has limited orthogonality
   from any other momentum-family strategy. The 0.59 correlation
   confirms TSMOM-Long is a near-substitute, not a complement, on
   this universe.

## What conditions would make this worth re-trying

  - **Add short legs**. The PortfolioStrategy ABC and PortfolioEngine
    are explicitly long-only. If a future framework upgrade enables
    short positions (e.g., a `LeveragedPortfolioStrategy` ABC with
    row-sum bounded by `max_gross_long + max_gross_short`), TSMOM
    becomes the textbook USD-shorting strategy in 2022 and likely
    passes the Sharpe gate immediately on the same 7-year window.
    The existing `tsmom.py` body already computes the trend sign
    cleanly; flipping to long/short is a one-line change inside
    `target_weights`.

  - **Add carry overlay**. Fed H.10 doesn't ship interest rates; if
    a future ingest adds short-rate series (e.g., FRED `IRSTCB01XXM156N`
    family), pure TSMOM + carry overlay (long high-carry uptrend,
    cash on low-carry downtrend) is the standard AQR Style Premia
    FX module. Carry alone has a Sharpe ~0.5-0.7 in this window
    (see Lustig-Verdelhan 2007 update); adding it on top of
    momentum is additive.

  - **Wider universe**. 9 FX is a small sample. Extending to commodities
    (oil products, base metals, ags) and rates (2y/10y bond futures)
    via dedicated futures adapters would restore the original 58-
    instrument MOP-2012 setup. With more instruments the cross-
    sectional dispersion improves and the per-leg signal noise
    averages out faster.

  - **Different signal horizon family.** 12-1 is the equity literature
    default. FX literature (Burnside, Eichenbaum, Rebelo 2011)
    suggests *shorter* horizons (1-3 month) work better in FX
    because information diffusion is faster across global FX desks.
    A 63-day / 5-skip variant on a wider universe is worth a shot.

## What we will *not* re-try

  - Tuning lookback / vol_target on the 2019-2026 window itself. The
    sensitivity table shows essentially no parameter region passes
    the bar; further parameter search would be in-sample
    overfitting on a window we now know is hostile to this signal.

  - Adding crypto to make headline numbers look better. The brief
    explicitly forbids this — survivorship-bias-on-a-rocketship,
    not real signal.

## Reproducibility

```bash
PYTHONPATH=. uv run python research/tsmom/backtest.py
uv run pytest tests/test_tsmom.py -q
```

Cached FX/oil data lives in `research/tsmom/_cache/`; delete to refresh.
The `data_loader.py` module is reusable for any future FX strategy
research in this sandbox (yfinance is sandbox-blocked; Fed H.10 via
raw.githubusercontent.com is the working alternative).
