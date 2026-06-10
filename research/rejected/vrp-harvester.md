# VRPHarvester — Volatility Risk Premium harvest, SPY-anchored

**Author**: agent/research-2026-06-10-vrp-harvester
**Status**: **REJECTED** — does not clear acceptance on traditional markets.
See §6 for the precise criteria checked and §7 for the conditions under
which this strategy would be worth revisiting.

The strategy code, unit tests, and validation harness are clean and were
left in place (`src/quant/strategy/vrp_harvester.py`, `tests/test_vrp_harvester.py`,
`research/vrp_harvester_backtest.py`). This branch is **not for merge** —
it is preserved so the next agent can re-run the validation if either
(a) the data allowlist grows to include a real US-equity universe, or
(b) a multi-asset extension that genuinely diversifies is wired up.


## 1 · Selection rationale

The repository as of this round ships twelve strategies. Eleven key off
**price** (trend-line crossovers, Donchian breakouts, oscillator bands,
return-sign momentum, range trading); one (`bb_reversion`) is a
regime-conditioned mean reversion. **None** use volatility itself as a
state variable — the closest the repo gets is the `regime.py`
`apply_vol_target` utility, which is a wrapper that no leaf strategy
consumes directly.

The candidates the brief enumerated were filtered against:

- **Single-asset, daily-bars compatible** (no fundamental data, no option
  surface beyond VIX) — required because the sandbox's
  `raw.githubusercontent.com` allowlist effectively exposes one usable US
  ticker (SPY) plus the VIX and FX-truncated-to-2022 (per
  `research/meta/2026-05-07-bottlenecks.md` and the §3 data note below).
- **Cleanly distinct from the existing twelve** — pairs trading, pure
  cross-sectional factors, and quality/value were ruled out by data
  constraints; calendar effects and short-horizon RSI variants would have
  collided with BBReversion's territory.
- **Backed by published evidence with a clear causal story** — VRP
  harvesting on SPY is the canonical example: Bollerslev-Tauchen-Zhou
  (2009), Bekaert-Hoerova (2014), with the Whaley (2009, 2013) VIX
  literature on the institutional plumbing.

That intersection pointed to VRP-conditioned long/flat SPY. It seemed a
high-probability winner under criterion 2 (low correlation to the
existing trend-heavy lineup) and a plausible winner under criterion 3
(strong economic story).

It turned out to be one of those — see §5.


## 2 · Strategy formulation

For a single asset with close `c_t` and an exogenous reference
annualized-volatility series `iv_t` (e.g., `vix_t / 100`):

```
rv_t      = stdev_w(log(c_t / c_{t-1})) · sqrt(periods_per_year)
vrp_raw_t = iv_t − rv_t
sig_t     = SMA_smooth(vrp_raw).shift(1)
trend_t   = SMA_trend(c).shift(1)

long_entry_t = (sig_t > entry_th)  AND  (c_t > trend_t)
long_exit_t  = (sig_t < exit_th)   OR   held_for_max_hold_bars
```

State machine: events → long/flat via vectorized ffill, with a separate
O(n) walk to apply the `max_hold` time-stop (path-dependent because exit
at t resets the holding-clock used at t+1). This is the same pattern
`bb_reversion.py` uses.

**Default parameters** (literature, not tuned):

| param            | default | source                                  |
|------------------|---------|-----------------------------------------|
| `rv_window`      | 21      | VIX horizon is 30 calendar days (= 21 trading) |
| `smooth_window`  | 5       | one trading week                        |
| `entry_threshold`| 0.0     | any positive VRP is a long              |
| `exit_threshold` | −0.02   | hysteresis band of 2 vol points         |
| `trend_window`   | 200     | Connors-style 200-DMA gate              |
| `max_hold`       | 0       | no time stop (VRP exit is path-aware)   |

For non-equity assets (FX, crypto) we substitute `iv_t` with the asset's
own 252-day rolling realized vol. The strategy then degenerates to a
"short-term vol below its own long-term anchor" signal — the natural
generalization when no implied-vol benchmark is observable.


## 3 · Backtest setup

### Data sources (sandbox-constrained)

The agent's sandbox restricts outbound HTTP to
`raw.githubusercontent.com`. Verified usable daily-OHLC sources at the
time of this run:

| Symbol | Source repo                                  | Range                    |
|--------|----------------------------------------------|--------------------------|
| SPY    | `willhjw/big_movers`                         | 2000-01 → 2026-03-20     |
| VIX    | `datasets/finance-vix`                       | 1990-01 → 2026-06        |
| EURUSD | `ejtraderLabs/historical-data`               | 2012-12 → 2022-03        |
| ^GSPC  | `vijinho/sp500`                              | 1950 → 2018-12 (stale)   |
| BTC/ETH| `coinmetrics/data`                           | 2010+ → 2026-04          |

`^GSPC` was rejected as a second traditional anchor — the public file
stops at 2018-12-21, so it cannot witness any post-2019 regime.
**Traditional anchors used**: SPY (primary, 2018-01 → 2026-03) and
EURUSD (cross-asset, 2014-01 → 2022-03). Crypto BTC/ETH ran in
supplementary mode only (per the brief's anti-rocketship rule).

### Mechanics

- Long/flat states with one-bar execution delay (decision at t executes
  at t+1's close).
- Fees: SPY 5 bps each side, EURUSD 2 bps each side, crypto 10 bps each
  side. Symmetric on entry and exit.
- Periods per year: SPY/EURUSD 252, crypto 365.

### Walk-forward / OOS

Two procedures, both with **zero in-sample tuning** — parameters are
literature defaults (§2):

- A single 70/30 train/test split for the headline OOS Sharpe.
- An expanding-window 5-fold split, starting after a 365-bar warm-up,
  to verify regime-robustness across non-overlapping out-of-sample
  windows.


## 4 · Headline numbers

```
SPY  (2018-01 → 2026-03,  2065 bars, 5 bps round-trip)
  full-sample VRPHarvester(21/5/0/-0.02/t200):
    Sharpe=0.53  CAGR=7.00%  MaxDD=-33.22%  TotRet=74.15%
  walk-forward 70/30:  IS Sharpe=0.26,  OOS Sharpe=0.59
                       OOS CAGR=5.63%,  OOS MaxDD=-10.05%
  expanding 5-fold:    4/5 positive,  mean=+0.72,  median=+0.87

EURUSD  (2014-01 → 2022-03,  2121 bars, 2 bps round-trip)
  full-sample VRPHarvester(own-252d RV reference):
    Sharpe=-0.01  CAGR=-0.22%  MaxDD=-12.05%
  walk-forward 70/30:  IS Sharpe=-0.05, OOS Sharpe=-0.20
  expanding 5-fold:    2/5 positive,  mean=+0.48 (driven by 2 strong folds, 0 in 2 dead folds)
```

### Regime breakdown — SPY (full sample, fixed default params)

```
2019 calm bull            Sharpe= 1.36   Total return=+15.9%   MaxDD= -6.6%
2020 COVID & rebound      Sharpe=-0.36   Total return=-13.3%   MaxDD=-33.2%
2021 bull                 Sharpe= 2.01   Total return=+28.8%   MaxDD= -5.4%
2022 rate-hike bear       Sharpe=-0.28   Total return= -3.4%   MaxDD=-12.9%
2023 recovery             Sharpe= 1.45   Total return=+19.2%   MaxDD=-10.3%
2024 rally                Sharpe= 2.05   Total return=+27.1%   MaxDD= -8.4%
2025-26 cycle high        Sharpe= 0.44   Total return= +5.6%   MaxDD=-10.1%
```

### Parameter sensitivity — SPY

5×4 grid around the literature centre (rv_window ∈ {10,21,30,42,63} ×
smooth ∈ {1,5,10,20}) gives Sharpe min=0.35, mean=0.55, max=0.90 — a
spread of 101% of mean. This is **above the brief's ≤30% threshold** for
parameter stability, which is itself enough to fail criterion 1 even
before the Sharpe-vs-1.0 question.

### Correlation against existing strategies — SPY daily returns

```
              VRP    BB    SMA    Don   BuyHold
VRPHarvester  1.00  0.61  0.62   0.40   0.76
BBReversion   0.61  1.00  0.23  -0.00   0.57
SmaCrossover  0.62  0.23  1.00   0.57   0.61
Donchian      0.40 -0.00  0.57   1.00   0.49
BuyHold       0.76  0.57  0.61   0.49   1.00
```

`avg |corr| with baselines = 0.54`. **Above the brief's 0.4 ceiling for
criterion 2** at the default parameters.


## 5 · Diagnosis — why this didn't clear the bar

### Mechanism

VRP harvesting works *when the option market is functioning normally*:
implied vol prints above realized vol because option sellers are
collecting an honest insurance premium, and the resulting equity-return
forecast (Bollerslev-Tauchen-Zhou's R²-of-5% number) carries through.

It fails in two specific failure modes the SPY backtest illustrated:

1. **Vol-shock transitions** (March 2020, mid-2022). When realized vol
   suddenly catches up to implied vol, VRP collapses *while the market
   is also falling*. The strategy is already long going into the
   collapse (the 200-DMA filter was happy because pre-crash close > MA)
   and rides the drawdown down. The COVID 2020 regime took a -33% drawdown
   here on a strategy whose theoretical worst case "should" have been
   bounded by the trend filter.

2. **Slow grind-lower bear** (2022). VIX stayed elevated (20-30) but
   realized vol stayed almost as elevated; VRP was thin-positive, the
   200-DMA was repeatedly retested-and-failed, and the strategy
   entered-on-rallies-exited-on-pullbacks five times. Sharpe -0.28 over
   the year.

In contrast, every calm bull regime (2019, 2021, 2023, 2024) showed
Sharpe ≥ 1.36 with single-digit drawdowns. The strategy is doing
*exactly* what the literature predicts on the data it was designed for.

### What the brief specifically asks for and we don't deliver

> Criterion 3: 在某 regime（**特别是 2022 熊市 / 高波动期**）上传统市场
> 表现强，且经济意义解释清晰

The brief's preferred regime for criterion 3 is *precisely* the regime
where VRP harvesting fails. Strong performance in 2019/2021/2023/2024
satisfies the letter of "在某 regime 表现强" but not the spirit.

### Can stricter parameters rescue criterion 2?

Yes, but only at the cost of criterion 1. Sweep of `entry_threshold` on
SPY (single 70/30 OOS):

```
entry_th  smooth  full_sharpe  oos_sharpe   oos_dd    time_in_mkt   corr(BH)  corr(SMA)  corr(BB)  corr(Don)
 0.04      5        +0.50        +0.60     -10.33%      64%           0.72      0.62       0.64      0.36
 0.08      5        +0.40        +0.60      -7.50%      47%           0.66      0.49       0.63      0.27
 0.10      5        +0.14        +0.14      -6.75%      28%           0.57      0.35       0.59      0.21
 0.12      5        +0.52        -0.90      -4.15%      19%           0.35      0.40       0.12      0.24
```

At `entry_threshold = 0.12` the strategy is in market only 19% of the
time and average |corr| drops to 0.28 — clearly under the 0.4 ceiling.
But OOS Sharpe also drops to **−0.90**. The high-VRP signals that
remain *do* fire during regime breaks (when VRP is widest because vol
itself is high), and the OOS window happens to not contain a normal-VRP
bull leg long enough to amortize the cost. So criterion 1 fails in the
opposite direction.

There is no `(entry_threshold, smooth)` cell that delivers OOS Sharpe ≥
1.0 *and* average correlation < 0.4 on the SPY validation. Both knobs
trade against each other in a way that lines up with the strategy's
physics: the wider the VRP threshold, the rarer the fire, the more
selective the entries — but the rarer the entries, the more they
coincide with regime-transition tails rather than normal harvesting.

### EURUSD

The EURUSD validation is a dead-end. Without a proper implied-vol
benchmark, the "own 252-day RV" reference reduces the strategy to "long
when short-vol < long-vol," which is **not** what VRP harvesting is.
The full-sample Sharpe is essentially zero (-0.01) and parameter
sensitivity (-0.12 to +0.19) is worse than noise. The headline number
is informative only as a negative result: it confirms that the VRP
edge is *option-market-specific*, not a generic vol-regime artefact.


## 6 · Acceptance criteria — final verdict

The brief specifies three OR-criteria, of which at least one must hold
on a traditional-market symbol:

| Criterion                                    | SPY result            | EURUSD result            | Verdict |
|----------------------------------------------|-----------------------|--------------------------|---------|
| 1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, stable params | OOS Sharpe 0.59, params unstable (101% spread) | OOS Sharpe -0.20 | **FAIL** |
| 2. avg \|corr\| with baselines < 0.4         | 0.54 at defaults; below 0.4 only when Sharpe goes negative | 0.48 | **FAIL** |
| 3. Strong in some regime + clean story       | Sharpe ≥ 1.36 in 4/7 regimes; fails in 2022 bear (the brief's named example) | n/a | **PARTIAL** |

Criterion 3 partially holds, but the brief specifically lists 2022 bear
/ high-vol as the preferred named regime, and this strategy's *failure*
mode is exactly that regime. We mark this REJECTED rather than make a
soft-acceptance argument the brief is explicitly worded against.


## 7 · Conditions under which this is worth revisiting

1. **A genuine US-equity universe arrives.** Multi-asset VRP harvesting
   on (SPY, QQQ, IWM, XLF, XLE, XLK, etc.) lets cross-sectional VRP
   ranking pick the highest-premium subset at each bar, which is the
   structure the AQR / cross-sectional-volatility literature actually
   trades. Single-asset SPY is a degenerate case of that universe.

2. **VIX term structure becomes accessible.** The VIX9D / VIX / VIX3M /
   VIX6M cone lets the strategy condition not just on the level of the
   premium but on its slope, which decomposes the "vol shock vs. normal
   harvest" regimes that drive the failure modes in §5. The VIX
   term-structure trade is one of the brief's listed candidate
   directions and a logical sequel.

3. **Combine with a vol-spike fade exit.** A complementary "panic
   detection + delayed re-entry" overlay (block entries while VIX > 35
   AND VIX is still rising; reactivate once it has come back down 20%
   from its peak) might cleanly avoid both failure modes. Quick
   exploration this round showed the static VIX cap alone doesn't move
   the OOS Sharpe — the dynamic re-entry timing is the missing piece.

4. **Pair with a daily-Treasury-yield variable.** Bekaert-Hoerova (2014)
   show VRP's predictive power is conditional on the risk-free rate.
   A daily 10y or 3m yield series (FRED `DGS10`, hosted on `raw.gh` in
   `datasets/yield-curve-rates` for the older window) would let the
   strategy condition entries on the joint VRP × yield regime, which is
   the actual academic specification.

The strategy is left on this branch in working form, ruff-clean,
mypy-strict-clean, 14/14 unit tests passing alongside the existing 64,
and the validation harness reproducible via
`uv run python research/vrp_harvester_backtest.py`. Building on it is
cheaper than starting over.
