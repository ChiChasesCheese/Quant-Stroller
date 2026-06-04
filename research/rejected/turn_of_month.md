# Turn-of-Month — rejected (effect decayed on modern liquid markets)

**Author**: `agent/research-2026-06-04-turn-of-month`
**Status**: REJECTED. Strategy does not meet acceptance criteria on
traditional markets at literature-default parameters. Implementation,
tests, and validation harness are preserved on this branch for future
re-evaluation under different conditions (longer history, different
markets, weight-of-evidence ensemble, etc.).

## 1 · The idea, and why it was a reasonable thing to try

The turn-of-month (ToM) seasonal effect is one of the oldest and best-cited
calendar anomalies in equities:

- Ariel (1987), *JF*: 100 % of the equity premium on CRSP value-weighted
  shows up in the first half of the month, 1963-1981.
- Lakonishok & Smidt (1988), *RFS*: average daily Dow return on the last
  trading day of month T plus first three trading days of month T+1 is
  roughly **4-5× the unconditional daily mean** over the period 1897-1986.
- McConnell & Xu (2008), *FAJ*: the effect persists on the S&P 500
  through 2005, with magnitude comparable to the original Lakonishok
  findings; documented on non-US developed markets too.
- Etula, Rinne, Suominen, Vaittinen (2020): a structural story — pension
  contributions, payroll-driven cash inflows, fund rebalancing flows
  concentrate around the calendar boundary. Not a pure behavioural
  anomaly, so harder to fully arbitrage away.

It is also a *natural diversifier* to the 12 strategies already on `main`,
all of which are either trend-following (sma_crossover, trend_following,
dual_momentum, cs_momentum, risk_parity variants, …) or single-asset
price-band mean reversion (bb_reversion, grid). ToM reads only the
calendar — its return rhythm is mechanically orthogonal to anything that
keys on price history.

## 2 · How the implementation looks

`src/quant/strategy/tom.py` is a 200-line single-asset `Strategy`
subclass with the same shape as `bb_reversion.py`:

```
in_window_t = (day(ts_t) <= post_days) | (day(ts_t) > days_in_month - pre_days)
in_uptrend_t = close_t > SMA_trend(close)_{t-1}            # optional, default on
target_state_t = in_window_t & in_uptrend_t
entry_t / exit_t = state-edge events
```

Calendar-day window rather than trading-day, because the trading-day
version requires knowing whether bar `t+1` falls in the same calendar
month — i.e. it leaks one bar of look-ahead. The calendar version
captures roughly the same days (last 3 calendar days ≈ last 1-2 trading
days, first 3 calendar days ≈ first 2 trading days on US equity
calendar) and has clean causality (`signals[t]` is a function of
`bars[:t+1]`).

All 15 unit tests in `tests/test_tom.py` pass; `mypy src/quant/strategy/tom.py`
is strict-clean; ruff is clean. The implementation is correct — the
question that follows is purely empirical.

## 3 · Data used (no crypto in the acceptance verdict)

The sandbox blocks all hosts except `raw.githubusercontent.com`. Three
new GitHub-hosted public datasets unblock proper US-equity + FX
validation on this branch (added to `research/data_loader.py`):

| Asset    | Source                                              | Range            | Notes                               |
|----------|-----------------------------------------------------|------------------|-------------------------------------|
| SPY      | MarcusJMyrick/Quantitative-Strategy-Engine-QSE-     | 1999-11 → 2025-06| no splits, raw OHLC works directly  |
| AAPL     | STAT682FinalProject/backtesting (Adj Close column)  | 2014-01 → 2024-11| split-adjusted; MarcusJMyrick AAPL was *not* adjusted (2020-08-31 4:1 split shows up as −75 % day) |
| MSFT     | STAT682FinalProject/backtesting                     | 2014-01 → 2024-11| split-adjusted                      |
| JPM      | STAT682FinalProject/backtesting                     | 2014-01 → 2024-11| split-adjusted                      |
| EURUSD   | datasets/exchange-rates (Country=Euro, inverted)    | 1999-01 → 2026-05| FX daily close                      |
| USDJPY   | datasets/exchange-rates (Country=Japan)             | 1999-01 → 2026-05| FX daily close                      |
| BTC, ETH | coinmetrics (existing)                              | 2019-01 → 2026-05| crypto cross-check only             |

Cost model: US equity 5 bps, FX 2 bps, crypto 10 bps per side. Returns
periodicity 252 / 252 / 365.

## 4 · Headline numbers — none clear the bar

Acceptance criterion 1: OOS Sharpe ≥ 1.0 on a traditional market.
70/30 train/test split, default `pre=3, post=3, trend=200`:

| Market | Full-sample Sharpe | OOS Sharpe | OOS MaxDD | OOS CAGR | Long-time |
|--------|-------------------:|-----------:|----------:|---------:|----------:|
| SPY    |             +0.16  |     −0.04  |   −11.8 % |  −0.4 %  |    13.5 % |
| AAPL   |             +0.34  |     −0.44  |   −16.5 % |  −3.6 %  |    14.0 % |
| MSFT   |              0.00  |     −0.58  |   −19.6 % |  −4.5 %  |    15.1 % |
| JPM    |             +0.04  |     −0.01  |   −13.2 % |  −0.4 %  |    13.5 % |
| EURUSD |             −0.02  |     −0.54  |   −12.0 % |  −1.2 %  |    10.5 % |
| USDJPY |             +0.12  |     −0.24  |   −10.5 % |  −0.6 %  |    10.0 % |

None of the six clear the 1.0 hurdle. Five of six are *negative* OOS
Sharpe.

Acceptance criterion 2: correlation < 0.4 against existing strategies.
Average |corr| of TOM-daily-returns vs (SmaCrossover, BBReversion) on
each market:

| Market   | |ρ(TOM, SMA)| | |ρ(TOM, BBR)| | avg | Passes? |
|----------|-------------:|-------------:|----:|:-------:|
| SPY      |        0.351 |        0.158 |0.25 |   ✓     |
| AAPL     |        0.413 |        0.188 |0.30 |   ✓     |
| MSFT     |        0.330 |        0.165 |0.25 |   ✓     |
| JPM      |        0.314 |        0.125 |0.22 |   ✓     |
| EURUSD   |        0.317 |        0.156 |0.24 |   ✓     |
| USDJPY   |        0.349 |        0.163 |0.26 |   ✓     |

Criterion 2 technically *passes* on every market. But a strategy that
loses money OOS does not have **diversification value** — it just has
**uncorrelated negative alpha**. The task brief's parenthetical
"(分散价值)" is unambiguous: the low correlation has to be on top of
something positive. Criterion 2 is rejected on weight-of-evidence
grounds, not on the literal numerical test.

Acceptance criterion 3: strong regime-conditional, especially 2022 bear.
Regime breakdown of TOM's full-sample equity, default params:

|  Regime           | SPY    | AAPL   | MSFT   | JPM    | EURUSD | USDJPY |
|-------------------|-------:|-------:|-------:|-------:|-------:|-------:|
| 2008 GFC          | −0.55  |  n/a   |  n/a   |  n/a   | −0.54  | −0.25  |
| 2009-15 reflation | −0.03  | −1.14  | +0.75  | −0.06  | −0.23  | +0.80  |
| 2016-19 grind     | −0.46  | +0.80  | −0.65  | −0.03  | +0.36  | +0.58  |
| 2020 COVID        | **+1.47** | +1.06  | **+1.72** | −0.86  | **+1.70** | −0.46  |
| 2021 bull         | +0.74  | +0.96  | +0.44  | +1.10  | −2.12  | +0.29  |
| **2022 bear**     | −0.97  | −0.43  | −1.12  | +0.91  | +0.46  | +0.37  |
| 2023 recovery     | +0.69  | +0.52  | +0.46  | +0.41  | −0.55  | −0.17  |
| 2024 rally        | −1.05  | −1.42  | −1.56  | −0.92  | −1.13  | −1.25  |
| 2025 cycle high   | −0.20  |  n/a   |  n/a   |  n/a   | −0.09  | −0.65  |

The 2020 COVID column is uniformly strong (SPY +1.47, MSFT +1.72,
EURUSD +1.70). 2022 is mixed: TOM **loses** on SPY (−0.97), AAPL,
MSFT, and is only mildly positive on the financials (JPM +0.91). The
2024 rally column is consistently the worst — the strategy is being
short-changed when the market is trending up most strongly, because the
trend filter holds it in (entries fire), but the trades themselves earn
the *off-window* drift instead of the *on-window* boost (the boost is
gone). Criterion 3 fails: no regime is strong on more than half the
markets, and 2022 (the regime the task brief specifically names) is
clearly bad on equities.

## 5 · Expanding walk-forward shows the decay

5-fold expanding-window OOS Sharpe (no per-fold tuning, defaults):

| Fold range          | SPY    | AAPL   | MSFT   | JPM    | EURUSD | USDJPY |
|---------------------|-------:|-------:|-------:|-------:|-------:|-------:|
| 1 (oldest ~3-5 yrs) | +1.30  | +0.53  | −1.26  | +0.20  | +0.17  | +0.13  |
| 2                   | +0.02  | +1.20  | +0.29  | −0.26  | +0.56  | +0.16  |
| 3                   | +0.06  | +0.82  | +1.35  | +0.06  | −0.33  | +0.86  |
| 4                   | −0.23  | +0.07  | −1.31  | +0.62  | −0.09  | +0.30  |
| 5 (newest)          | −0.38  | −0.79  | −0.97  | −0.15  | −0.78  | −0.25  |

The SPY column is the cleanest summary of the failure: Sharpe **1.30 in
2001-2006** → **−0.38 in 2020-2025**. This is exactly the decay the
literature has been documenting since Krishnan-Schwartz and Maberly-
Pierce (2004 onward): once a calendar anomaly enters the textbook, it
gets arbitraged out of the highly-liquid index names. SPY in 2001 had
something like 1/10 of its current daily volume; the structural
month-end pension-flow story used to dominate the price impact of
inattentive index traders. Today it does not.

## 6 · Variant sweep — no rescue available

`research/tom_explore.py` runs seven variants per market:

| Variant                  | SPY OOS | AAPL OOS | MSFT OOS | JPM OOS | EURUSD OOS | USDJPY OOS |
|--------------------------|--------:|---------:|---------:|--------:|-----------:|-----------:|
| pre3_post3_t200 (default)|  −0.04  |  −0.44   |  −0.58   |  −0.01  |   −0.54    |   −0.24    |
| pre1_post3_t200          |  +0.04  |  −0.44   |  −0.15   |  −0.87  |   +0.01    |   −0.13    |
| pre5_post3_t200          |   0.00  |  +0.07   |  +0.01   |  +0.42  |   −0.36    |   −0.19    |
| pre0_post4_t200 (post)   |  +0.05  |  −0.20   |  −0.18   |  −0.48  |   −0.08    |   +0.39    |
| pre3_post0_t200 (pre)    |  −0.10  |  −0.25   |  −0.58   |  +0.69  |   −0.78    |   −0.49    |
| pre3_post3_t50           |  −0.22  |  −0.13   |  −0.09   |  −0.02  |   −0.63    |   −0.37    |
| pre3_post3_NOFILTER      |  +0.16  |  −0.32   |  −0.52   |  −0.01  |   −0.29    |   −0.23    |

Reading this honestly:
- Each market has its "best" variant but the best variants are different
  across markets. JPM likes `pre-only` (Sharpe +0.69); USDJPY likes
  `post-only` (+0.39); AAPL likes `pre=5`; SPY likes `NOFILTER`. No
  cross-validating winner.
- The best single-market OOS Sharpe in the whole table is +0.69 (JPM
  pre-only). Picking that combination for production would be transparent
  in-sample tuning across the asset cross-section.
- The `pre=5` configurations are consistently the strongest on equities,
  matching the literature's emphasis on the *last day* of month T as the
  flow-dominated trading day. But even pre=5 only delivers ~+0.07 OOS
  on AAPL/MSFT — well below the 1.0 hurdle.

## 7 · Crypto cross-check (informational only)

| Market | Full Sharpe | OOS Sharpe | OOS MaxDD | Param-grid range |
|--------|------------:|-----------:|----------:|-----------------:|
| BTC    |       +0.41 |     −0.10  |   −13.2 % |  +0.28 → +1.08   |
| ETH    |     **+1.18** |     −0.21  |   −26.4 % |  +0.67 → +1.50   |

ETH full-sample Sharpe is **+1.18** with a uniformly-positive param grid
(min +0.67, max +1.50). 2021 bull regime on ETH gives Sharpe **+3.45**.
This is consistent with the structural story: crypto markets are smaller,
less arbitraged, and have weaker overlap with the institutional flow
calendar that drives the equity ToM. Boundary-of-month flows in crypto
appear to be earlier-cycle: the alpha that used to live in SPX 1990-2005
seems to live in ETH 2020-2024.

But per the task brief — and per the spirit of cross-validation — a
strategy is accepted only when it works on the *traditional* markets.
ETH +1.18 alone is exactly the "rocketship-survivorship-bias" the brief
warns against. Listed here for completeness, not as evidence for
acceptance.

## 8 · Why this was the right experiment to run anyway

- It exercised five extra data sources (SPY, AAPL, MSFT, JPM, EUR/USD,
  USD/JPY) that are now wired into `research/data_loader.py` and
  available to every subsequent agent. Previously the only US-listed
  instrument available was VIX. **This is a permanent infrastructure
  win** independent of whether ToM ships.
- It produced a clean, well-tested `Strategy` implementation (15
  passing tests; mypy / ruff strict-clean) that future agents can
  retest as the world evolves — e.g., if the brief's market list
  changes, or if longer history becomes available, or as an input
  into a regime-conditional weight-of-evidence model.
- It documented the literature ↔ modern-data decay, which is the kind
  of negative result that prevents the next agent from re-running the
  same experiment under a different name.

## 9 · Conditions under which ToM should be retried

1. **Longer pre-decade history.** The Lakonishok-Smidt sample
   (1897-1986) is mostly inaccessible from this sandbox. Adding a
   pre-1999 SPX/CRSP source (perhaps via a Robert Shiller CSV mirror
   on GitHub Pages) would let the literature claim be re-tested at
   higher statistical power.
2. **Combined with a momentum or volatility filter.** The strategy
   bleeds in 2024 specifically because we hold during a strong
   uptrend and earn the *non-ToM-day* drift instead of the *ToM-day*
   boost. A short-vol or low-vol regime overlay might keep us out
   during precisely those vertical-uptrend periods.
3. **As a small sleeve in an ensemble.** ToM's correlation with the
   trend / mean-reversion strategies on `main` averages 0.25 — that
   is the natural use case for it: a 5-10 % portfolio weight in a
   regime-overlay system, paired with a hard "if Sharpe < 0 over
   trailing 3 years, weight = 0" gate. A standalone deployment is
   not.
4. **As a quality benchmark for future calendar / seasonality work.**
   Anyone proposing a new seasonal anomaly (Halloween, December
   reversal, FOMC drift, January effect, …) should be required to
   show that *their* effect performs better than ToM on this same
   data + harness. ToM is the strongest of the documented seasonal
   effects; if the new one doesn't beat it, it almost certainly
   isn't real either.

## 10 · Files preserved on this branch

```
src/quant/strategy/tom.py                +234   TurnOfMonth strategy
tests/test_tom.py                        +198   15 unit tests
research/data_loader.py                  +84    SPY / STAT682 / FX adapters
research/tom_backtest.py                 +316   primary validation harness
research/tom_explore.py                   +73   variant sweep harness
research/rejected/turn_of_month.md       (this) the post-mortem
```

No file under `src/quant/strategy/`, `src/quant/alpha/`, or
`src/quant/backtest/` other than `tom.py` was modified. No existing
test was touched. The pre-existing 64 tests still pass.

## 11 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_tom.py -q
uv run mypy src/quant/strategy/tom.py
uv run ruff check src/quant/strategy/tom.py tests/test_tom.py research/

uv run python research/tom_backtest.py    # primary acceptance table
uv run python research/tom_explore.py     # variant sweep
```

The first run pulls a few small CSVs from `raw.githubusercontent.com`
(SPY ~600 KB, AAPL/MSFT/JPM ~250 KB each, FX ~3 MB) and caches them
under `research/data/`. Subsequent runs are fully offline.
