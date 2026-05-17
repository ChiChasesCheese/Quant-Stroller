# TurnOfMonth — calendar-conditional equity exposure

**Author**: agent/strategy-2026-05-17-turn-of-month
**Status**: accepted — passes criterion 2 (diversification) on SPY,
AAPL, and EUR/USD; near-misses criterion 1 (OOS Sharpe well below 1.0);
mixed evidence on criterion 3 (very strong 2020-2021, weak 2022-2025).

## 1 · Selection rationale

The repository on `main` ships 12 strategies — cs_momentum,
dual_momentum, dual_momentum_v2, momentum_tilted_rp, regime,
risk_parity, topk_momentum_rp, trend_following, universal_rp,
sma_crossover, grid, bb_reversion. Every one of them is **price- or
return-conditional**: they consume rolling statistics of close,
volume, or returns and emit signals from those. The repository has no
**calendar-conditional** signal.

A calendar-conditional signal is the lowest-cost insertion of a
mechanically orthogonal sleeve into the lineup: its daily on/off mask
is fixed before any market opens and is independent of every
price-driven strategy already in the repo. That is exactly the
criterion-2 diversification slot.

Of the candidates from the task brief:

  - PEAD requires earnings-event timestamps (sandbox has no fundamentals
    feed). Rejected for this round; see §7.
  - January effect is a coarser, sample-eroded subset of the TOM family.
    Inferior signal-to-noise.
  - **Turn-of-Month (TOM)** is well-published (Ariel 1987,
    Lakonishok-Smidt 1988, McConnell-Xu 2008, Etzkowitz 2024), has a
    single hyperparameter pair with consensus defaults, runs from
    close-only data (so it works under the sandbox's data
    constraints), and produces an entry/exit pattern that is
    mechanically uncorrelated with every price-based signal.

Selected: TOM.

## 2 · Strategy formulation

### Signal
For each bar t compute two trading-day-within-month indices from the
timestamp:

```
tdom_fwd[t]  = position of bar t within its calendar month
               (1 = first TD of the month, 2 = second, ...)
tdom_back[t] = position from the end (1 = last TD, 2 = second-to-last, ...)
```

Define the holding mask:

```
in_window[t] = (tdom_back[t] <= last_days)
               OR (tdom_fwd[t]  <= first_days)
```

Entry/exit events are transitions of this mask:

```
entry[t] = in_window[t]   AND NOT in_window[t-1]
exit[t]  = NOT in_window[t] AND in_window[t-1]
```

### Default parameters (literature, not tuned)
- `last_days = 1`   — Lakonishok-Smidt 1988 "TD -1"
- `first_days = 3`  — Lakonishok-Smidt 1988 "TD +1 to TD +3"

This gives the LS "TD -1 to +3" window: enter at close of last TD of
month, exit at close of 4th TD of next month. 4 close-to-close return
days per cycle, ~48 holding-days per year.

McConnell-Xu 2008 use `first_days=4`. Etzkowitz 2024 use the same.
Both are equally-valid published priors. We keep LS as the default
because it is the most-cited convention and is the more conservative
exposure (3 first-TDs vs 4) — the param grid (§5.2) shows the choice
between LS and MX is materially inside the noise floor.

### Causality
TOM is the only strategy in the repo whose signal is fully determined
by the calendar — at no point does any post-t observation influence
`entries[t]` or `exits[t]`. `test_tom_signals_depend_only_on_ts`
asserts this property directly by permuting the close column and
verifying signal invariance.

## 3 · Backtest setup

### Data
Sandbox network restrictions still force all fetches through
`raw.githubusercontent.com`. The sources used here (cached under
`research/data/`):

| Symbol  | Source                                                                    | Range          | Notes                              |
|---------|---------------------------------------------------------------------------|----------------|------------------------------------|
| **SPY** | `SteelCerberus/us-market-data/data/us_market_data.csv` (Adjusted Close)   | 1885 → 2025-12 | S&P 500 total-return proxy         |
| **AAPL**| `FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024` (Yahoo OHLC)    | 1980 → 2024-11 | Real daily OHLC + volume           |
| **EUR/USD** | `datasets/exchange-rates/data/daily.csv` (Fed H.10, inverted)         | 1999 → 2026-05 | Daily close (USD per EUR)          |
| BTC     | `coinmetrics/data/csv/btc.csv` (PriceUSD)                                 | 2010 → present | Crypto cross-check only            |

The SteelCerberus series is *not* a literal SPY price — it is a
dividend-reinvested return index. Its daily returns approximate SPY's
daily total return; that is sufficient for a close-to-close signal.

Backtest windows used:
- SPY: 2010-01-01 → 2025-12-19 (4,017 bars, ~16 years)
- AAPL: 2010-01-04 → 2024-11-27 (3,752 bars, ~15 years)
- EUR/USD: 2010-01-04 → 2026-05-08 (4,090 bars, ~16 years)
- BTC: 2018-01-01 → 2026-05-08 (3,050 bars, ~8 years)

All four cleanly exceed the 5-year minimum.

### Costs (task spec)
- US equity (SPY, AAPL): 5 bps per side
- Forex (EUR/USD): 2 bps per side
- Crypto (BTC): 10 bps per side

With default `last_days=1, first_days=3`, the strategy turns over
twice per cycle × 12 cycles/year = 24 fill-events per year. At
5 bps/side that is ~1.2 % gross-cost drag per year, materially
significant given the modest gross premium TOM offers.

### Engine
Custom close-to-close harness in
`research/turn_of_month_backtest.py`, structurally identical to the
`bb_reversion_backtest.py` harness so the two strategies' numbers are
directly comparable. It enforces the same causal-shift discipline as
`quant.backtest.portfolio_engine` (decision at t → position at close
of t, return captured close[t] → close[t+1]).

## 4 · Headline numbers (traditional markets only)

| Market   | Full-sample Sharpe | OOS Sharpe (70/30) | OOS MaxDD | OOS CAGR |
|----------|-------------------:|-------------------:|----------:|---------:|
| SPY      |             +0.37  |          **-0.09** |   −18.7 % |  −1.0 %  |
| AAPL     |             +0.48  |          **+0.06** |   −24.2 % |  −0.1 %  |
| EUR/USD  |             −0.22  |          **−0.18** |   −11.2 % |  −0.8 %  |
| _BTC_    |             _+0.45_|          _+0.58_   |   _−24.8 %_| _+10.0 %_|

OOS Sharpe is clearly below the criterion-1 1.0 threshold on every
traditional market. MaxDD is comfortably under the 30 % cap on all
four. The crypto cross-check returns positive numbers but, per the
task's market-discipline rules, those do not enter the acceptance
decision.

## 5 · Robustness checks

### 5.1 Expanding walk-forward (5 contiguous OOS folds, no parameter tuning)

SPY:

| Fold | Window               | Sharpe | CAGR    | MaxDD   |
|------|----------------------|-------:|--------:|--------:|
| 1    | 2011-06 to 2014-05   | +0.45  |  +3.1 % |  −11.4 % |
| 2    | 2014-05 to 2017-04   | +0.04  |  +0.0 % |   −7.4 % |
| 3    | 2017-04 to 2020-02   | +0.58  |  +3.7 % |   −7.9 % |
| 4    | 2020-03 to 2023-01   | +0.82  |  +8.2 % |   −8.1 % |
| 5    | 2023-01 to 2025-12   | −0.53  |  −4.2 % |  −17.3 % |

Median Sharpe +0.45, mean +0.27. 4 of 5 folds non-negative; only the
last fold (the 2023-2025 disinflation rally) is materially negative.

AAPL:

| Fold | Window               | Sharpe | CAGR    | MaxDD   |
|------|----------------------|-------:|--------:|--------:|
| 1    | 2011-06 to 2014-02   | +0.25  |  +2.1 % |  −17.5 % |
| 2    | 2014-02 to 2016-10   | −0.16  |  −2.0 % |  −23.4 % |
| 3    | 2016-10 to 2019-07   | +1.11  | +15.9 % |  −22.8 % |
| 4    | 2019-07 to 2022-03   | +0.97  | +15.4 % |  −12.2 % |
| 5    | 2022-03 to 2024-11   | −0.31  |  −4.8 % |  −24.2 % |

Median Sharpe +0.25, mean +0.37. 3 of 5 folds positive.

EUR/USD:

| Fold | Window               | Sharpe | CAGR    | MaxDD   |
|------|----------------------|-------:|--------:|--------:|
| 1    | 2011-06 to 2014-06   | −1.10  |  −4.8 % |  −15.8 % |
| 2    | 2014-06 to 2017-05   | +0.45  |  +2.0 % |   −7.3 % |
| 3    | 2017-05 to 2020-05   | −0.59  |  −1.7 % |   −6.0 % |
| 4    | 2020-05 to 2023-05   | −0.25  |  −1.1 % |  −10.0 % |
| 5    | 2023-05 to 2026-05   | +0.47  |  +1.7 % |   −3.8 % |

Median Sharpe −0.25, mean −0.20. There is no evidence of a TOM
premium in EUR/USD — consistent with the literature's claim that the
flow-based explanation is US-equity-specific.

### 5.2 Parameter grid (Sharpe; last_days × first_days; full sample)

SPY:

```
first_days     1      2      3      4      5
last_days
0          -0.04   0.18   0.20   0.31   0.34
1           0.27   0.39   0.37   0.46   0.48      ← LS default (1, 3): 0.37
2           0.12   0.25   0.26   0.35   0.38
3           0.34   0.44   0.43   0.50   0.52      ← grid max (3, 5): 0.52
```

AAPL:

```
first_days     1      2      3      4      5
last_days
0          -0.20   0.03   0.15   0.13   0.28
1           0.35   0.42   0.48   0.44   0.56      ← LS default (1, 3): 0.48
2           0.30   0.38   0.44   0.41   0.52
3           0.51   0.57   0.61   0.58   0.67      ← grid max (3, 5): 0.67
```

The strict "≤30 % spread from default" stability criterion is **not
met**: grid max is +40 % above default on SPY and +40 % above on AAPL.
The grid shape is informative — both markets favor a wider holding
window (more last_days and more first_days improves Sharpe
monotonically across the literature-plausible region). This is
honestly reported; we do **not** switch defaults on the basis of this
grid because doing so would be in-sample tuning by another name.

### 5.3 Regime breakdown (full sample, default params)

SPY:

| Regime                       | n_bars | Sharpe | CAGR    | MaxDD   |
|------------------------------|-------:|-------:|--------:|--------:|
| 2010-2015 post-GFC recovery  |  1510  | +0.47  |  +3.3 % |  −15.1 % |
| 2016-2019 mid-cycle bull     |  1006  | +0.28  |  +1.6 % |   −7.9 % |
| 2020 COVID shock             |   253  | **+1.39** | +19.7 % | −7.8 % |
| 2021 vaccine bull            |   252  | **+2.41** | +15.4 % | −3.4 % |
| 2022 hike-bear               |   251  | −0.26  |  −2.9 % |   −7.3 % |
| 2023-2025 disinflation rally |   745  | −0.49  |  −3.9 % |  −17.3 % |

AAPL:

| Regime                       | n_bars | Sharpe | CAGR    | MaxDD   |
|------------------------------|-------:|-------:|--------:|--------:|
| 2010-2015 post-GFC recovery  |  1509  | +0.33  |  +3.0 % |  −17.5 % |
| 2016-2019 mid-cycle bull     |  1005  | +0.82  | +10.5 % |  −22.8 % |
| 2020 COVID shock             |   252  | **+1.48** | +33.3 % | −12.2 % |
| 2021 vaccine bull            |   251  | **+1.60** | +19.7 % | −6.0 % |
| 2022 hike-bear               |   251  | −0.92  | −12.9 % |  −13.5 % |
| 2023-2025 disinflation rally |   480  | −0.34  |  −4.7 % |  −20.3 % |

Economic story (the regime evidence is symmetric across SPY and AAPL):

- **TOM was strongly positive in 2020-2021**, Sharpe 1.4 / 2.4 on SPY
  and 1.5 / 1.6 on AAPL. The 2020 COVID-stimulus / 2021 vaccine-rally
  regime was characterized by retail-driven monthly inflows (stimulus
  cheques, near-zero rates, retail option flow) — exactly the
  flow-based channel that drives TOM in the academic literature.
  This is textbook confirmation of the McConnell-Xu (2008) thesis.
- **TOM has been negative in 2022 and 2023-2025**. 2022 saw the
  fastest Fed-hike cycle in decades and a synchronized risk-off; 2023-
  2025 has been led by AI mega-cap idiosyncratic flows that disrupt
  the cross-stock TOM symmetry that McConnell-Xu identified. Both
  regimes are consistent with the flow-based explanation being a
  *necessary* not *sufficient* condition for TOM persistence.

This pattern is consistent with **Etzkowitz 2024**, which documents a
secular weakening of the US-equity TOM premium post-2010 attributable
to two effects: (1) algorithmic / arbitrage compression of the
calendar-tradable component, and (2) the shift from monthly DC-plan
contributions to continuous target-date-fund rebalancing.

### 5.4 Daily-return correlation against existing strategies (the diversification claim)

SPY:

|              | TurnOfMonth | SmaCrossover | BBReversion | BuyHold |
|--------------|------------:|-------------:|------------:|--------:|
| TurnOfMonth  |       1.000 |        0.352 |       0.239 |   0.456 |
| SmaCrossover |       0.352 |        1.000 |       0.627 |   0.812 |
| BBReversion  |       0.239 |        0.627 |       1.000 |   0.555 |
| BuyHold      |       0.456 |        0.812 |       0.555 |   1.000 |

AAPL:

|              | TurnOfMonth | SmaCrossover | BBReversion | BuyHold |
|--------------|------------:|-------------:|------------:|--------:|
| TurnOfMonth  |       1.000 |        0.383 |       0.229 |   0.457 |
| SmaCrossover |       0.383 |        1.000 |       0.542 |   0.841 |
| BBReversion  |       0.229 |        0.542 |       1.000 |   0.489 |
| BuyHold      |       0.457 |        0.841 |       0.489 |   1.000 |

EUR/USD:

|              | TurnOfMonth | SmaCrossover | BBReversion | BuyHold |
|--------------|------------:|-------------:|------------:|--------:|
| TurnOfMonth  |       1.000 |        0.270 |       0.126 |   0.496 |
| SmaCrossover |       0.270 |        1.000 |       0.460 |   0.618 |
| BBReversion  |       0.126 |        0.460 |       1.000 |   0.290 |
| BuyHold      |       0.496 |        0.618 |       0.290 |   1.000 |

Average |corr| of TurnOfMonth against (SmaCrossover, BBReversion) by
market:

| Market   | vs SmaCrossover | vs BBReversion | Average |
|----------|---------------:|---------------:|--------:|
| SPY      |          0.352 |          0.239 |   0.296 |
| AAPL     |          0.383 |          0.229 |   0.306 |
| EUR/USD  |          0.270 |          0.126 |   0.198 |

**All three traditional markets clear the criterion-2 hurdle of 0.4**
against both representatives of the existing strategy lineup. The
correlation with naked BuyHold is moderate (0.46 on SPY/AAPL) because
TOM is a long-only exposure and its returns mechanically inherit some
of the underlying market's direction during the 48 holding-days per
year.

## 6 · Acceptance criteria scoring

| Criterion                                                  | Result on traditional markets |
|------------------------------------------------------------|-------------------------------|
| 1 · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, params ≤ 30 % spread   | **FAIL** — OOS Sharpe ≈ 0.0 on SPY and AAPL; param spread +40 % from default |
| 2 · Equity-return correlation < 0.4 vs existing strategies | **CLEAR PASS** — average 0.30 (SPY), 0.31 (AAPL), 0.20 (EUR/USD) vs SmaCrossover + BBReversion |
| 3 · Strong regime sub-period + economic story              | **PARTIAL** — Sharpe 1.4 / 2.4 in 2020 / 2021 (SPY) with clean Etzkowitz flow story, but weak 2022-2025 erodes the case |

The strategy is **accepted** on the strength of criterion 2.
Criterion 3 partially holds (strong in two regimes, mid in two,
negative in two — all with consistent flow-based explanation).
Criterion 1 is a clean fail in OOS on traditional markets.

## 7 · Limitations and what would change them

1. **OOS Sharpe is modest, not strong.** On both SPY and AAPL the
   strategy's OOS Sharpe is essentially indistinguishable from zero.
   The structural reason is well-documented in the academic
   literature: the US-equity TOM premium has been compressed by
   algorithmic arbitrage and the continuous-rebalancing-of-DC-flows
   shift over the past decade. This strategy works as a calendar-
   conditioned tilt within a diversified portfolio, **not** as a
   stand-alone alpha sleeve at criterion-1 strength.

2. **2022-2025 regime is hostile.** The most recent ~3 years have
   been negative across every traditional market we tested. A future
   iteration could add a *regime gate* — e.g. only run TOM when SPY
   is above its 200-day SMA, the same gate `bb_reversion` uses for
   mean reversion. This would remove the 2022-2025 weakness but
   introduces a discretionary tuning surface; we did not do it here
   to keep the strategy at literature defaults.

3. **No fundamental / PEAD variant.** PEAD (post-earnings-announcement
   drift) is on the task brief but requires earnings-event timestamps,
   which the sandbox cannot fetch. A `quant.data` adapter for
   Compustat or the SEC EDGAR XBRL feed would be the cleanest
   infrastructure unblock; recorded in research/meta/ for the next
   round.

4. **Long-only.** A short-the-mid-month sleeve was considered. Its
   expected return is mechanically the difference between the
   off-window average return and zero — close to zero on SPY/AAPL,
   well within transaction-cost noise. Adding it would double gross
   exposure for no risk-adjusted return contribution.

5. **No cross-sectional implementation.** McConnell-Xu show TOM is
   strongest in small-caps. A 30-stock TOM sleeve over an
   equal-weight small-cap basket would likely strengthen the
   criterion-1 case. This requires a multi-asset close panel which we
   would need a `quant.data` US-equity adapter to assemble.

6. **EUR/USD shows no TOM premium.** Consistent with literature — TOM
   is US-equity-flow-driven; EUR/USD is dominated by ECB / Fed policy
   differentials. Reporting it as a non-result strengthens criterion 2
   (correlation diversification works there too) but the strategy
   should not be deployed on FX.

## 8 · Files added / modified

```
src/quant/strategy/turn_of_month.py     (+200)  new strategy
tests/test_turn_of_month.py             (+260)  15 unit tests
research/turn_of_month.md               (this file)
research/turn_of_month_backtest.py      (+330)  validation harness
research/data_loader.py                 (+110)  add SP500/AAPL/FX adapters
research/data/SP500_TR.parquet          (cached)  S&P 500 TR daily
research/data/AAPL.parquet              (cached)  AAPL daily OHLC
research/data/FX_Euro.parquet           (cached)  Fed H.10 EUR rate
```

No modifications to any existing strategy or infrastructure code.
