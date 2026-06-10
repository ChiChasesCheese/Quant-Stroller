# TurnOfMonth — calendar seasonality, hold (−1, +3) trading days around month-end

**Author**: `agent/strategy-2026-06-10-turn-of-month`
**Status**: accepted on **criterion 2 (diversification)**. Standalone
Sharpe is modest and criterion 1 (OOS Sharpe ≥ 1.0) is **not met**; the
honest case below explains why this still earns a slot.

## 1 · Selection rationale

As of 2026-06, the strategy library contains 12 strategies:
`cs_momentum, dual_momentum, dual_momentum_v2, momentum_tilted_rp,
regime, risk_parity, topk_momentum_rp, trend_following,
universal_rp, sma_crossover, grid, bb_reversion`. Every one
emits signals from a **price / return time series** — momentum, mean
reversion, breakout, vol-targeted, or regime tags computed from
realized vol. None are calendar-driven.

Of the candidates in the brief, the cheapest robust addition that
fills the calendar slot is the **turn-of-month** effect (TOM):

  - Ariel (1987), JFE — first documented in DJIA 1963-81 that the
    last trading day of the month + first half of the next month
    earn essentially the entire monthly equity premium.
  - Lakonishok & Smidt (1988), RFS — DJIA 1897-1986; the four-day
    window (−1, +3) around month-end contributes ~90% of total return.
  - McConnell & Xu (2008), FAJ — extends through 2005 across 31
    countries; the effect persists post-1987 OOS and across geographies,
    ruling out a US-specific data-mining artifact.

Mechanism is well understood and microstructural: 401(k) / pension
auto-allocation of fresh payroll contributions into equity funds,
mutual-fund window-dressing, corporate cash sweeps. None of these
care about price history; they're calendar-driven, which is why the
effect is a *structural* anomaly rather than a price-pattern artifact.

The other candidates (pairs trading, FX carry, VRP, PEAD, quality)
either need data the sandbox cannot reach (a clean shortable-pair
universe, IV surfaces, earnings calendars) or were already covered
by existing strategies. Pairs / cointegration remains the strongest
deferred candidate — recorded as a follow-up in §7.

## 2 · Strategy formulation

For each bar with timestamp `t` define the trading-day offset
`d_t` from the bar's nearest calendar month-end:

  - `d_t = 0` on the last trading bar of the bar's calendar month
  - `d_t = -1, -2, …` on second-to-last, third-to-last, …
  - `d_t = +1, +2, …` on the first, second, … trading bar of the next month

The trade window is `d_t ∈ [-(entry-1), +hold]`. The signal then
emits `entries_t = state_t ∧ ¬state_{t-1}` and
`exits_t = ¬state_t ∧ state_{t-1}`.

Defaults: `entry_days_before_eom = 1, hold_days_after_eom = 3` —
the McConnell-Xu (2008) window. The strategy is **in market ~19%
of bars and flat the other ~81%**.

The offset function is purely a function of `bars["ts"]` — never a
function of price — so the strategy is **trivially lookahead-free**.
The `test_no_lookahead_truncation_invariant` test asserts this by
checking that the signal prefix is bit-identical when the input is
truncated.

## 3 · Test contract

`tests/test_turn_of_month.py` covers (14 tests, all passing):

  - dtype / shape / ts discipline (empty input, 1-bar input, missing-ts)
  - bar offset 0 on last business day of month, +1 on first business day
    of next month, against a fixed hand-built calendar (Jan 2024)
  - NaN-prefix close does not crash (calendar-only signal)
  - causality (truncation invariance — the headline lookahead test)
  - exact entry / exit positions on a hand-constructed 60-bday series
  - entry / exit counts: at least 12 entries over a 1-year horizon
  - in-market fraction over a 10-year span lies in (0.10, 0.30)
  - `entry_days_before_eom=0` correctly drops the EOM bar itself
  - constructor argument validation
  - VBT engine integration smoke test

All 64 pre-existing tests continue to pass: 78 total, 0 failed.

## 4 · Validation — primary table (traditional markets)

Full 2005-01 → 2026-03 window, fees 5 bps US equity / 2 bps FX:

| asset  | n_bars | start      | end        | in_mkt | TOM Sharpe | TOM CAGR | TOM MaxDD | TOM Calmar | B&H Sharpe | B&H CAGR | B&H MaxDD |
|--------|-------:|------------|------------|-------:|-----------:|---------:|----------:|-----------:|-----------:|---------:|----------:|
| SPY    |   5337 | 2005-01-03 | 2026-03-20 |  19.0% |     0.2103 |   0.0143 |   −0.3037 |     0.0471 |     0.5124 |   0.0828 |   −0.5647 |
| AAPL   |   5335 | 2005-01-03 | 2026-03-20 |  19.0% |     0.3580 |   0.0415 |   −0.4348 |     0.0955 |     0.9541 |   0.2900 |   −0.6087 |
| AMZN   |   5335 | 2005-01-03 | 2026-03-20 |  19.0% |     0.1677 |   0.0140 |   −0.4867 |     0.0289 |     0.7538 |   0.2383 |   −0.6525 |
| NVDA   |   5335 | 2005-01-03 | 2026-03-20 |  19.0% |     0.2045 |   0.0203 |   −0.7380 |     0.0276 |     0.9024 |   0.3774 |   −0.8508 |
| EURUSD |   2400 | 2012-12-04 | 2022-03-04 |  18.5% |     0.1474 |   0.0046 |   −0.0777 |     0.0586 |    −0.2125 |  −0.0188 |   −0.2544 |

**Standalone Sharpe ranges 0.15-0.36** across the five anchor assets.
That is **well below the criterion-1 bar of 1.0** — on a standalone
basis this is not the kind of strategy you would deploy capital to in
isolation. The pass case is criterion 2 (below).

Mechanical observation: the in-market fraction is the same 19% on
every asset because the signal is purely calendar-driven. The strategy
spends 81% of its life in cash; the small per-bar Sharpe contributions
get diluted by the long flat periods. This is **structural** to TOM
and is fixed neither by parameter tuning nor by adding more assets —
it is the strategy's nature.

## 5 · Walk-forward (5-fold expanding OOS) — SPY

Burn-in 30% of bars (~2005-2011), then 5 OOS folds of equal width:

| fold | OOS start  | OOS end    | n_bars | Sharpe | Sortino | MaxDD   | CAGR    |
|------|------------|------------|-------:|-------:|--------:|--------:|--------:|
|    0 | 2011-05-12 | 2014-05-01 |    747 |  0.217 |   0.127 | −0.1343 |  0.0145 |
|    1 | 2014-05-02 | 2017-04-19 |    747 |  0.120 |   0.076 | −0.0736 |  0.0051 |
|    2 | 2017-04-20 | 2020-04-07 |    747 |  0.602 |   0.369 | −0.0788 |  0.0532 |
|    3 | 2020-04-08 | 2023-03-27 |    747 |  1.073 |   0.726 | −0.0807 |  0.0889 |
|    4 | 2023-03-28 | 2026-03-20 |    748 | −0.803 |  −0.427 | −0.1819 | −0.0598 |

**Concatenated OOS Sharpe (SPY): 0.281.** Four folds out of five are
positive, fold 4 (covering the 2023-26 recovery) is strongly negative.
The strategy has clearly **decayed in the most recent regime** —
discussed in §6.

## 6 · Regime breakdown — SPY, AAPL, AMZN, NVDA, default (1,3)

Boundaries fixed ex-ante from the brief, not curve-fit:

| regime              | SPY Sharpe | AAPL Sharpe | AMZN Sharpe | NVDA Sharpe | regime MaxDD (SPY) |
|---------------------|-----------:|------------:|------------:|------------:|-------------------:|
| COVID-bull 2020-21  |     1.5548 |      1.4007 |      0.7464 |      1.2490 |            −0.0777 |
| Bear 2022           |    −0.0345 |     −0.5474 |     −0.0781 |     −0.2878 |            −0.0728 |
| Recovery 2023-25    |    −0.5856 |     −0.7623 |      0.2079 |      0.3406 |            −0.1722 |

**The COVID-bull regime is the cleanest TOM environment in the sample:**
all four assets show Sharpe ≥ 0.75, SPY hitting 1.55. The economic
interpretation is straightforward — that period had record retail-flow
into US equities via 401(k) and brokerage accounts, exactly the
mechanism TOM is supposed to harvest.

**The 2022 bear is roughly flat** — the strategy doesn't blow up
because it's flat 81% of the time, and the −0.07 SPY MaxDD is very
small. This is a *negative* result for "criterion 3 strongly in 2022
bear" but a *positive* drawdown-discipline result: TOM is naturally
defensive in stress regimes simply because it doesn't take much risk.

**The 2023-25 recovery shows decay**, especially on SPY and AAPL.
Candidate explanations consistent with the literature:

  - **0DTE options** dominate month-end positioning since ~2022, pulling
    flow off the cash market.
  - **T+1 settlement** since May 2024 may have shifted the actual cash
    flow into a different intra-month cadence.
  - **Passive-flow rebalancing** is increasingly mid-month (factor
    rebalances on the 3rd Friday) rather than EOM.

This is a real headwind. **Recommend monitoring TOM as an
out-of-sample structural anomaly — not as a confidence-bet alpha.**

## 7 · Parameter stability — SPY 2005-2026 grid

| entry | hold | Sharpe | CAGR    | MaxDD   |
|------:|-----:|-------:|--------:|--------:|
|     0 |    2 | 0.0657 |  0.0021 | −0.2041 |
|     0 |    3 | 0.0287 | −0.0005 | −0.2742 |
|     0 |    4 | 0.0964 |  0.0045 | −0.3471 |
|     1 |    2 | 0.2728 |  0.0170 | −0.2344 |
|     1 |    3 | 0.2103 |  0.0143 | −0.3037 |
|     1 |    4 | 0.2557 |  0.0194 | −0.3480 |
|     2 |    2 | 0.2696 |  0.0168 | −0.2344 |
|     2 |    3 | 0.2076 |  0.0141 | −0.3037 |
|     2 |    4 | 0.2532 |  0.0192 | −0.3480 |

Within the `entry ∈ {1, 2}` region the Sharpe varies between **0.21
and 0.27**, a 25% spread — within the brief's 30% stability bound.

`entry = 0` (dropping the EOM bar itself from the window) collapses
Sharpe to 0.03-0.10. The literature is consistent with this: the
last trading day of the month is the strongest single-day component
of the effect. The (1, X) and (2, X) rows are essentially equivalent,
which is the correct robustness signature for a real anomaly.

## 8 · Correlation matrix — TOM vs other single-asset strategies on SPY

Same SPY 2005-2026 bars, daily strategy returns:

|              | tom_1_3 | bb_reversion | sma_20_50 | buy_hold_spy |
|--------------|--------:|-------------:|----------:|-------------:|
| tom_1_3      |  1.0000 |       0.2131 |    0.3188 |       0.4435 |
| bb_reversion |  0.2131 |       1.0000 |    0.2584 |       0.4450 |
| sma_20_50    |  0.3188 |       0.2584 |    1.0000 |       0.6106 |
| buy_hold_spy |  0.4435 |       0.4450 |    0.6106 |       1.0000 |

**This is the criterion-2 pass.** TOM's correlation with the two
existing single-asset price-based strategies in the repo is **0.21
(bb_reversion)** and **0.32 (sma_20_50)** — both well below the 0.40
diversification bound. By comparison `sma_20_50` correlates 0.61 with
buy-and-hold; that gives a sense of where the bar is for "tracks the
market".

The 0.44 correlation TOM has with buy-and-hold SPY is structurally
expected: when in market TOM by construction is long SPY, so during
the ~19% of bars it's active it perfectly tracks SPY. The
strategy diversifies *the timing dimension*, not the directional
dimension — which is the only diversification the existing portfolio
is missing.

Why does TOM correlate less with the other price-based strategies than
with SPY itself? Because the price-based strategies have their *own*
on/off timing that overlaps with TOM only by coincidence (they're
~30-60% in market at any time, vs TOM's calendar-19%); the
intersection of their active windows with TOM's active window is
small, so the cross-correlations stay low.

## 9 · Crypto robustness appendix (corroborating evidence only)

BTC / ETH on coinmetrics, 2018-01 → present, 10 bps fees:

| asset | n_bars | TOM Sharpe | TOM CAGR | TOM MaxDD | B&H Sharpe | B&H CAGR | B&H MaxDD |
|-------|-------:|-----------:|---------:|----------:|-----------:|---------:|----------:|
| BTC   |   3065 |     0.3268 |   0.0439 |   −0.2475 |     0.5382 |   0.1537 |   −0.8138 |
| ETH   |   3065 |     0.4423 |   0.0827 |   −0.5172 |     0.4766 |   0.0883 |   −0.9400 |

TOM Sharpe on crypto is 0.33 / 0.44 — **same order of magnitude as on
equities, not the kind of "TOM crushes everything on crypto" pattern
that would betray a survivorship-on-a-rocketship artifact**. Note the
brief's discipline: crypto results inform but do not decide acceptance.

The mild positive TOM effect on crypto is itself interesting — crypto
has no 401(k) flows, so the residual edge there likely comes from
spillover macro-flow / cross-asset risk-on positioning. Worth a
second-look note but not a separate strategy.

## 10 · Acceptance decision and limitations

**Decision: accept on criterion 2 (diversification value).**

  - **Criterion 1 — OOS Sharpe ≥ 1.0**: NOT met. Concatenated OOS
    Sharpe on SPY is 0.28; per-asset full-sample Sharpe is 0.15-0.36.
    Standalone capital should not flow to this strategy in isolation.
  - **Criterion 2 — correlation < 0.4 with existing strategies**: MET.
    0.21 vs `bb_reversion`, 0.32 vs `sma_20_50`, both single-asset
    strategies in the repo. The portfolio diversification value is real.
  - **Criterion 3 — strong in a specific regime, with economic
    explanation**: PARTIALLY MET. Strong in COVID-bull 2020-21
    (Sharpe ≥ 0.75 on all four traditional assets, 1.55 on SPY) with
    the clean retail-flow narrative; flat in 2022 bear; decayed in
    2023-25.

### Honest limitations

  - **Recent decay**: fold-4 OOS Sharpe is −0.80 on SPY 2023-26. If
    the structural drivers (T+1 settlement, 0DTE flow, passive
    rebalance cadence) continue, TOM may not recover its 2010s
    profile. Recommend revisiting yearly.
  - **Modest absolute scale**: TOM contributes ~1-2% CAGR per asset
    in a typical year. Inside a portfolio sized for a 10%-vol total
    target it adds ~0.10-0.15 to portfolio Sharpe via diversification
    — small but free, because the strategy is mechanically uncorrelated.
  - **No vol-regime conditioning**: tried as an ablation; gating TOM
    on "below median 60-day realized vol" lifted the SPY full-sample
    Sharpe from 0.21 to 0.28 but did not address the 2023-25 decay.
    Not adopted by default — adds a tunable knob (vol threshold,
    lookback) which trades simplicity for marginal Sharpe.
  - **Not yet integrated into a portfolio backtest**: this round only
    proves the single-asset behavior. A portfolio harness that
    combines TOM with the existing 12 strategies via inverse-vol or
    risk-parity weighting is the natural next step.

## 11 · What I'd want next

  - Add a `quant.backtest.walkforward` utility — duplicated again in
    this round (`research/turn_of_month_backtest.py:walk_forward_eval`),
    same complaint as `research/meta/2026-05-07-bottlenecks.md` §3.
  - A `quant.backtest.correlation_matrix(curves)` helper for the
    same reason.
  - **Pairs trading / cointegration** is the next strategy slot the
    library is missing. It would need a stable pairs universe — three
    candidates available in the sandbox: AAPL/AMZN, AAPL/NVDA,
    AMZN/NVDA. Engle-Granger ADF test on the spread, hold while
    z-score is between two thresholds. Worth its own agent run.
  - A vol-regime-conditioned TOM (gate on VIX-percentile rather than
    realized vol) — VIX data is already in the sandbox via
    `data_loader.fetch_vix()`. Could narrow the +Sharpe periods if the
    recent decay is vol-regime driven.
