# MultiHorizonTrend — **REJECTED** (not differentiated vs existing trend strategies)

**Branch**: `agent/research-2026-06-03-multi-horizon-trend`
**Status**: rejected — passes none of the three acceptance criteria on
traditional markets, despite a clean economic story and a working,
ABC-conformant implementation. Code is retained on this branch so a
future agent can reuse it (e.g. as the entry-gate for a cross-sectional
variant); see "Conditions worth re-trying" at the bottom.

## 1 · Hypothesis

Time-Series Momentum (Moskowitz, Ooi & Pedersen 2012, *JFE*) uses
``sign(R_12m)`` as the trade direction signal. The robustness work in
that paper, and the CTA replication note Hurst-Ooi-Pedersen (2017, *JPM*),
both report the same effect on 1m / 3m / 6m horizons. Pedersen's
*Efficiently Inefficient* Ch. 12 conjectures that **requiring agreement
across multiple horizons** should suppress false positives in chop
regimes while still catching genuine trend continuations. Combined with
LeBeau's classic Chandelier-ATR trailing stop (1990s, popularised in
Schwager's *Stock Market Wizards*), this gives a clean two-leg system:

  - **Entry gate**: ``sign(R_21) == sign(R_63) == sign(R_126) == +1``
  - **Exit**: Chandelier — close drops more than ``atr_mult × ATR_at_entry``
    below the post-entry running max. ATR sampled at entry, fixed for
    the duration (the variant used in Schwager-style backtests, rather
    than LeBeau's original running-ATR formulation).

The strategy is mechanically distinct from every existing strategy in
the repo:
- ``sma_crossover``: single SMA cross — one horizon, no ATR stop.
- ``trend_following``: Donchian channel breakout — single price-extrema
  rule, portfolio-level.
- ``bb_reversion``: counter-trend.
- ``dual_momentum``: monthly all-in rotation between risk and safe assets.

A long-or-flat single-asset Strategy gated by multi-horizon agreement
with a volatility-locked exit was a structurally empty slot in the
repo's strategy library.

## 2 · Implementation

`src/quant/strategy/multi_horizon_trend.py` — 215 lines.

Key design choices:
- **Causal**: every rolling stat (`pct_change` returns, Wilder ATR) is
  `shift(1)`-ed so today's close is never inside its own window. This is
  the same discipline `bb_reversion` and `trend_following` use.
- **Path-dependent loop**: the chandelier anchor (post-entry max) and
  the at-entry ATR are per-trade quantities. There is no vectorized
  primitive for "reset on entry"; we walk forward once in O(n) with a
  numpy buffer. Same precedent as `bb_reversion`'s max-hold counter.
- **Optional regime exit** (off by default): exposed via the
  `regime_exit` constructor flag. The default behaviour is "exit on
  chandelier alone" because the regime-flip exit empirically generates
  whipsaw — the 1-month return flips sign frequently in chop and
  pre-emptively closes positions that the chandelier would have held
  through. Documented in the rationale below.

Tests: 14 in `tests/test_multi_horizon_trend.py`. Parameter validation,
shape/dtype contracts, NaN tolerance, flat-input no-signal, gate
semantics (any-horizon-negative blocks entry; all-three-positive opens
the gate), chandelier exit fires on drawdown of `atr_mult × ATR`,
wider ATR holds longer, no-lookahead truncation invariance, full VBT
engine smoke test. All pass.

## 3 · Validation setup

### Data
Six US individual stocks (the broadest selection available within the
sandbox's `raw.githubusercontent.com` allowlist) — MSFT, KO, NVDA,
SBUX, NFLX, CRM — 2019-01-02 → 2026-04-13. KO is included as a
deliberately low-vol staple counter-anchor to the tech-heavy bulk.
BTC and ETH are run as crypto cross-checks under the round's
discipline that crypto results do not enter the acceptance decision.

The data fetcher uses public GitHub-hosted CSV repositories
(`kalilurrahman/*Stockdata` for the seven kalilurrahman tickers,
plus AAPL as a backup that was not used in the main analysis). The
fetcher and a cache layer are added to `research/data_loader.py` for
the next agent's reuse.

### Fees / annualisation
US equity: 5 bps per side, 252 ppy.
Crypto: 10 bps per side, 365 ppy.

### OOS
- Static 70/30 (in-sample / out-of-sample) cut on 2019-2026.
- Expanding-window walk-forward, 5 non-overlapping folds, min_train = 504
  bars (~2 years).
- Both report Sharpe / CAGR / MaxDD.

### Parameter robustness
A 3×3 grid around the literature default (15/45/90, 21/63/126, 30/90/180)
× (atr_mult ∈ {2, 3, 4}). A robust strategy's Sharpe varies smoothly
across the grid.

### Regime breakdown
Calendar-year slices: 2020 COVID & rebound, 2021 bull, 2022 bear,
2023 recovery, 2024 rally, 2025 cycle high, 2026 YTD.

### Correlation matrix
Daily-return correlations vs `SmaCrossover(20/50)`, single-asset
Donchian(20/10), `BBReversion(20/2.0/200/h10)`, and buy-and-hold —
all run under the same harness so the comparison is apples-to-apples.

## 4 · Results

### 4.1 OOS summary (chandelier-only exit, default)

| Ticker | OOS Sharpe | OOS CAGR | OOS MaxDD | Full Sharpe | avg \|corr\| w/ existing |
|--------|-----------:|---------:|----------:|------------:|------------------------:|
| MSFT   |       0.12 |    0.7%  |   -17.4%  |        0.71 |                    0.52 |
| KO     |      -0.35 |   -4.3%  |   -22.5%  |       -0.25 |                    0.45 |
| NVDA   |      -0.62 |  -18.2%  |   -38.0%  |        1.01 |                    0.55 |
| SBUX   |       0.15 |    1.1%  |   -20.4%  |        0.08 |                    0.45 |
| NFLX   |       0.51 |    8.8%  |   -24.9%  |        0.60 |                    0.51 |
| CRM    |      -0.05 |   -1.9%  |   -24.5%  |        0.46 |                    0.47 |

Best OOS Sharpe: 0.51 (NFLX). Average correlation against the existing
trend family (`sma_crossover` + `trend_following`): roughly 0.5-0.7.
Against `bb_reversion`: ~0.02 (essentially orthogonal — but that just
reflects that one is trend and the other is anti-trend, both single-
asset; it does not mean MHT adds new information beyond the existing
trend strategies).

### 4.2 Crypto cross-check (NOT decisive)

| Ticker | OOS Sharpe | Full Sharpe | Buy-and-hold Sharpe |
|--------|-----------:|------------:|--------------------:|
| BTC    |       0.36 |        0.95 |                0.97 |
| ETH    |      -0.13 |        0.87 |                0.88 |

MHT does not outperform buy-and-hold on crypto either, which is itself
informative: the strategy mostly just times the same trends that buy-
and-hold rides, and pays a fee drag for the privilege.

### 4.3 Expanding walk-forward (5 folds, no tuning)

| Ticker | pos folds | mean Sharpe | median Sharpe |
|--------|----------:|------------:|--------------:|
| MSFT   |       3/5 |       -0.13 |         +0.17 |
| KO     |       3/5 |       -0.03 |         +0.00 |
| NVDA   |       3/5 |       +0.38 |         +0.51 |
| SBUX   |       2/5 |       -0.72 |         -0.36 |
| NFLX   |       4/5 |       +0.41 |         +0.79 |
| CRM    |       4/5 |       +0.58 |         +0.30 |
| BTC    |       3/5 |       +0.60 |         +0.24 |
| ETH    |       3/5 |       +0.10 |         +0.35 |

Mixed: works decisively only on NFLX and CRM. SBUX is a wash, KO
slightly negative, MSFT and NVDA neutral-to-bad.

### 4.4 Parameter stability (3×3 horizon × atr_mult grid)

| Ticker | grid min | grid mean | grid max | spread / mean |
|--------|---------:|----------:|---------:|--------------:|
| MSFT   |     0.30 |      0.49 |     0.62 |          65% |
| KO     |    -0.47 |     -0.34 |    -0.18 |          87% |
| NVDA   |     0.94 |      1.11 |     1.21 |          24% |
| SBUX   |    -0.30 |     -0.07 |     0.17 |         669% |
| NFLX   |     0.04 |      0.29 |     0.45 |         140% |
| CRM    |     0.35 |      0.49 |     0.71 |          73% |

NVDA's grid is the only one that is uniformly above zero and inside the
30%-spread target. Most others have spreads well above 30%, meaning the
result is parameter-sensitive even before walk-forward.

### 4.5 Regime breakdown — the one bright spot

The 2022 bear-regime row across all six US stocks:

| Ticker | MHT 2022 MaxDD | MHT 2022 total return | Approx buy-hold 2022 MaxDD |
|--------|---------------:|----------------------:|---------------------------:|
| MSFT   |        -11.7% |                -11.7% |                       -32% |
| KO     |        -16.1% |                -11.1% |                       -16% |
| NVDA   |        -11.9% |                 -9.2% |                       -64% |
| SBUX   |        -13.3% |                 -5.4% |                       -39% |
| NFLX   |        -24.3% |                -12.5% |                       -71% |
| CRM    |          0.0% |                  0.0% |                       -52% |

The multi-horizon gate stayed shut for most of 2022, sidestepping the
deep tech-bear cleanly on NVDA, NFLX, CRM, SBUX. On MSFT and KO the
gate opened briefly and the chandelier got us out. **This is the only
criterion where the strategy genuinely earns its keep.**

But criterion 3 of the spec asks for "strong regime sub-period
performance ... and economic intuition" — the strategy is *defensively*
strong in bear regimes (it goes flat), not *offensively* strong. Going
flat in 2022 is fine, but it's also what every trend filter does. The
existing `bb_reversion`'s regime filter does it; `trend_following`'s
Donchian breakout-and-breakdown does it; even `sma_crossover` does it.
Multi-horizon agreement is not a uniquely valuable defensive mechanism.

## 5 · Why this strategy doesn't differentiate

Looking honestly at the daily-return correlations, MHT vs `sma_crossover`
is 0.6-0.7 across every traditional market, and MHT vs single-asset
`Donchian` is 0.5-0.7. Mechanically these strategies are doing the
same thing on the same data: catching the central body of trends and
exiting in chop. The multi-horizon gate just makes MHT exit *sooner*
in chop than Donchian — which protects more drawdown but also exits
too many genuine trend continuations.

The strategy's Sharpe is dominated by:
- ✅ Strong capture in 2020/2021/2023/2024 bull runs (Sharpe 1.0-1.7)
- ❌ Mediocre-to-bad results in 2022 bear (the gate stays shut but the
  occasional breakout still chops)
- ❌ Bad results in 2025-2026 (the AI rally got increasingly choppy
  late, with several deep retracements that triggered chandelier
  exits before the rally resumed)

The 2025-2026 sub-period dominates the OOS split (70/30 cut places it
all in OOS) and that's where the strategy underperforms.

## 6 · What conclusion to draw

This is a working, well-tested, literature-backed trend strategy whose
empirical edge on individual US stocks is statistically similar to the
existing single-window trend strategies in the repo — but with higher
turnover (multi-horizon gate flips more often than a single SMA cross
in chop) and consequently lower Sharpe.

The strategy is reasonable as an **ablation reference** ("if I require
agreement across more horizons, do I make more or less money?") but does
not pull its weight as a standalone production strategy.

## 7 · Conditions worth re-trying

The implementation is left on this branch (not removed) because there
are two specific re-trial conditions where it could earn its keep:

1. **Cross-sectional variant**. The multi-horizon agreement gate has
   real value as a *cross-sectional filter*: rank a universe of US
   stocks by 21d return *among the subset that has all three horizons
   positive*. This would be a hybrid of `cs_momentum` and this work.
   The hypothesis is that the entry gate filters out names whose recent
   momentum is a fluke, so the cross-sectional ranking sees a cleaner
   pool. This requires a multi-asset bar panel (the existing equity
   data has 8 names; need ~20+ for cross-section). Out of scope for
   one round.

2. **TSMOM short side with a separate short-leg model**. The current
   strategy is long-or-flat. Daniel-Moskowitz (2016, *JF* "Momentum
   crashes") documents that adding the short side improves the diversifier
   value of TSMOM at the cost of crash risk. The repo's single-asset
   engines are long-only, so adding shorts requires either a new
   engine or a market-neutral wrapper. Worth doing once such an engine
   exists; not standalone.

3. **Multi-asset basket aggregation**. Instead of running MHT on each
   asset independently, run on a basket weighted by inverse vol — this
   is the AQR-style CTA replication. The per-asset signals are noisy
   but the average across a basket of 10+ uncorrelated assets is
   smoother. The existing `topk_momentum_rp` and `momentum_tilted_rp`
   strategies show that aggregation alone has compounding value.

## 8 · Infrastructure notes (for the next agent)

Two pieces of infrastructure added in this round that earn their keep
regardless of MHT's fate:

- `research/data_loader.py::fetch_equity()` — pulls daily OHLCV from
  the `kalilurrahman/*Stockdata` and `kishoreramakrishnan-ds/...`
  GitHub repositories, caches under `research/data/<TICKER>.parquet`.
  Covers MSFT, NVDA, NFLX, CRM, SBUX, KO, MA, PLTR, AAPL through
  ~2026-04. This is the first sandbox-compatible US equity data source
  the repo has. The previous round's `research/meta/...-bottlenecks.md`
  recommended exactly this.

- `research/multi_horizon_trend_backtest.py` — contains a reusable
  walk-forward expanding-window harness, regime breakdown helper, and
  return correlation matrix utility. These were also flagged as
  missing infra in the previous round's meta note. A future agent can
  copy-adapt this script as the validation template for a new strategy.

## 9 · Acceptance criteria, re-checked

- **Criterion 1** (≥1 traditional ticker with OOS Sharpe ≥ 1.0 and
  MaxDD ≤ 30% and parameter stability): **FAIL**. Best OOS Sharpe is
  NFLX 0.51. NVDA had Full Sharpe 1.01 but OOS -0.62, and a 38% MaxDD
  in OOS.
- **Criterion 2** (correlation with existing strategies < 0.4): **FAIL**.
  Average |corr| with sma_crossover and trend_following is 0.45-0.55
  on every traditional market. Low correlation against `bb_reversion`
  (~0.02) is mechanical (trend vs anti-trend), not informative.
- **Criterion 3** (strong regime sub-period performance + clean economic
  story): **PARTIAL**. Genuinely defensive in 2022 bear, with DDs
  ~12-25% across names vs buy-hold 30-65%. But this is what every
  trend filter does; the multi-horizon gate is not a uniquely valuable
  defensive mechanism, and the 2025-2026 OOS chop more than gives back
  the defensive value.

Rejecting. The work is documented here; the code stays on this branch
for future re-use under one of the conditions in §7.
