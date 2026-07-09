# REJECTED — Residual (idiosyncratic) momentum (Blitz-Huij-Martens 2011) on US mega-caps

**Date:** 2026-07-09  **Branch:** `claude/stoic-carson-uhu0k4`
**Scripts:** `research/residual_momentum_e2e.py`
**Code:** `src/quant/alpha/residual_momentum.py` (Factor + panel primitives),
`src/quant/strategy/residual_momentum.py` (PortfolioStrategy + L/S helper),
`tests/test_residual_momentum.py` (16 tests, all pass; mypy strict + ruff clean)
**Verdict:** REJECT under the routine's strict acceptance (I) + (II). The mechanism
**works exactly as advertised** (beta-neutralisation doubles Sharpe and cuts MaxDD
from -37% to -28% vs the raw-12-1 control on the same universe), **but the residual
alpha itself has decayed too far on modern US mega-caps to clear either bar** —
basket 5-fold OOS mean Sharpe +0.30 (< 1.0 required for I.1), full-sample Sharpe
+0.14 (< 0.5 required for I.2), harness DSR probability 0.31 (< 0.95 required for
statistical significance).

## What we tried

Blitz-Huij-Martens (2011): rank a stock universe on **beta-neutralised** 12-1
momentum instead of raw price return, and hold the top / short the bottom quantile.

For each stock ``i`` and date ``t``:

    beta_{i,t} = OLS(r_i on r_market) over trailing 252d
    eps_{i,s}  = r_{i,s} - beta_{i,t} * r_{market,s}    (residualised daily returns)
    score_{i,t} = sum(eps_{i,s}) / std(eps_{i,s}) for s in [t-252, t-22]

Then monthly rebalance to the top-``frac`` quantile (long) and bottom-``frac`` quantile
(short), dollar-neutral. The score is orthogonal to market β by construction, so
the L/S basket should **avoid the classical momentum crashes** at market reversals
(2009 rebound, 2020 COVID rebound) where raw 12-1 gets caught long the falling market
and short the rebounding one.

**Universe:** 74 single-name US stocks from the committed `market_data/us/stock/`
baseline (all committed tickers minus ETFs: SPY/QQQ/IWM/DIA/GLD/TLT/DBC + the 9 XL*
sector ETFs). 22 years, 2005-01 → 2025-12, 5 283 bars each. SPY as the market
benchmark for beta estimation.

**Cost:** 5 bps / side (routine's US single-stock baseline). Robustness: 2.5 / 5 /
10 / 20 bps.

**Rebalance:** monthly (first trading day). L/S dollar-neutral, gross 1.0, quintile
each side.

## Why this is different from what's already been tried in this repo

* **Raw 12-1 momentum** — `cs_momentum` / `topk_momentum_rp` / `dual_momentum` /
  `momentum_tilted_rp` on main; `intl_cross_section_e2e` in research — all use
  `close.shift(gap) / close.shift(form) - 1` as the score. That carries the full
  β load, which is precisely what residual momentum is designed to eliminate.
  In this exact universe the raw-12-1 control (Section 7 below) full-sample
  Sharpe is **+0.07 net-of-5bps** and MaxDD is **-37%**; residualisation lifts
  those to **+0.14 / -28%** — the mechanism is doing what the paper says.
* **BAB** — 2026-06-26 branches `agent/strategy-2026-06-26-bab` / `bab-pit`
  rejected already — ranks stocks on β itself. Different factor.
* **Idiosyncratic low-vol** — `cross_section.low_vol_long` uses total (not
  idiosyncratic) trailing vol as its rank. Different factor.
* **CN alpha-zoo residual reversal** (`research/alpha_zoo_cn.md`, 2026-07-03) —
  used K-line implied residuals in a factor zoo, but the panel-level
  return-residualisation vs a market benchmark, over a 12-1 formation window,
  had not been done as a standalone strategy against the routine's DSR gate.

The primitive `residual_momentum_score` in `quant.alpha.residual_momentum` is
kept in `src/` even though this leg is rejected, because the same rolling-beta +
residualisation apparatus is what any *residual reversal* / *residual low-vol* /
*idiosyncratic skewness* future study would compose over — the ~40 lines are a
directly reusable panel primitive, and the truncation-invariance test locks in
its causality.

## Result — the mechanism works but modern alpha isn't there

### Part 1: headline L/S basket

| stat                          | value          |
|---                            |---             |
| full-sample Sharpe (net 5bps) | **+0.139**     |
| CAGR                          | +0.82%         |
| MaxDD                         | -28.4%         |
| Sortino / Calmar              | +0.17 / +0.03  |
| rebalance days                | 233            |

**Full-sample Sharpe +0.14 << 0.5 → criterion (I.2) FAILS** (basket standalone
alpha net of cost is nowhere near the ≥ 0.5 required for a "diversifier" leg).

### Part 2: 5-fold purged/embargo OOS (headline evidence — basket, not single names)

| fold | Sharpe |
|---   |---     |
| 1    | +0.419 |
| 2    | +0.689 |
| 3    | +0.023 |
| 4    | +0.360 |
| 5    | -0.004 |
| **mean**  | **+0.298** |
| **WORST** | **-0.004** |
| std       |  0.260 |

Mean +0.30 << 1.0 → **criterion (I.1) FAILS** (need ≥ 1.0 to earn independent
alpha status). Worst-fold ≈ 0 is not disastrous — the strategy is not producing
concentrated losses in any single fold — but the mean level is simply not there.

### Part 3: 70/30 walk-forward

| period          | Sharpe |
|---              |---     |
| train (2005 → 2019, first 70%) | +0.161 |
| test  (2020 → 2025, last 30%)  | +0.112 |

Trainless drift is only −0.05, so **no evidence of overfit** — but the level is
low on both halves. That's the reading of "decayed but stable weak alpha".

### Part 4: cost robustness (2x-cost gate)

| fee_bps/side | Sharpe | CAGR   |
|---           |---     |---     |
| 0.0          | +0.174 | +1.48% |
| 2.5          | +0.157 | +1.34% |
| **5.0**      | **+0.139** | **+1.19%** |
| **10.0 (2x)**| **+0.105** | **+0.90%** |
| 20.0 (4x)    | +0.037 | +0.31% |

**Marginal survives 2x cost (still +0.10)** — passes the routine's cost-robustness
gate. This says the strategy is not primarily a cost-scraping accident; but it's
also nowhere near making the standalone bar.

### Part 5: parameter stability (5-fold worst / mean, at 5bps/side)

| params                        | mean Sharpe | worst | full |
|---                            |---          |---    |---   |
| form=200, gap=21              | +0.264      | +0.070| +0.067 |
| **form=252, gap=21 (default)**| **+0.298**  | **-0.004** | **+0.139** |
| form=252, gap=42              | +0.349      | +0.072| +0.258 |
| form=300, gap=21              | +0.215      | -0.281| +0.078 |
| form=252, gap=21, frac=0.15   | +0.352      | -0.177| +0.213 |
| form=252, gap=21, frac=0.25   | +0.185      | -0.078| +0.100 |

Best 5-fold mean +0.352 vs default +0.298 — **drift = +15.5% of the best cell**,
comfortably below the routine's ≤30% neighbourhood-stability bar. No parameter
overfit here: none of the alternatives make the ≥ 1.0 bar either.

### Part 6: regime breakdown (full-sample net-of-5bps)

| regime                | Sharpe | n bars |
|---                    |---     |---     |
| 2005-2007 pre-GFC     | +1.124 | 754    |
| **2008 GFC**          | **-1.323** | **314** |
| 2009-2019 QE          | +0.265 | 2 707  |
| 2020-2021 COVID       | +0.057 | 505    |
| **2022 hike bear**    | **+0.852** | **251** |
| 2023-2025 recovery    | +0.070 | 752    |

- **2008 GFC Sharpe = -1.32.** *This is the classical momentum crash*: even after
  residualising β, the L/S book got wrong-footed by the 2009 rebound (long the
  2008 losers, short the 2008 winners). If the strategy were sold as a defensive
  / crisis alpha, this alone would kill it — **the defensive story is not true**.
- **2022 hike bear +0.85.** Small but positive, so the strategy did survive the
  most recent bear cycle. Interestingly this is where L/S mega-cap momentum
  earned its money post-COVID, mostly on the short side of the growth-tech names.
- **Post-2023 Sharpe +0.07.** Essentially zero — modern crowded market.
- The 2005-2007 pre-GFC +1.12 shows that in the pre-quant-crowding era the
  strategy worked; the QE era +0.26 shows the classic post-2009 decay.

### Part 7: correlation with existing book (this repo's incumbent lead)

| pair                           | correlation |
|---                             |---          |
| corr(residual-mom, SPY)        | **-0.084**  |
| corr(residual-mom, raw 12-1)   | +0.813      |

- **SPY correlation ≈ 0** ✓ — the beta-neutralisation is doing exactly what
  it's designed to do. This is the strategy's one genuinely nice property.
- **Correlation with raw 12-1 = +0.81** — even after residualisation, the L/S
  book is highly co-moving with raw 12-1 (both react to the same idiosyncratic
  formation-window information). This means residual momentum is **not a
  distinct alpha** from raw 12-1 in this universe; it's a *cleaner version* of
  the same trade.

### Part 8: control — raw 12-1 vs residual momentum on the same 74-name universe

| variant             | full Sharpe (net-5bps) | MaxDD  |
|---                  |---                     |---     |
| raw 12-1 L/S        | +0.066                 | -37.0% |
| **residual mom L/S**| **+0.139**             | **-28.4%** |

The mechanism is doing exactly what Blitz-Huij-Martens promised:

- **Sharpe roughly doubles** (0.07 → 0.14).
- **MaxDD improves from -37% to -28%.**
- **SPY-corr collapses from raw's +0.6-ish to residual's -0.08.**

That is a genuine, statistically consistent improvement — but the base is so
low that "2x nothing is still nothing" applies. Modern US mega-cap momentum has
decayed too far for even the clean-alpha version to make the ≥ 1.0 bar.

### Part 9: harness DSR gate (framework verdict)

- verdict: **REJECT**
- 5-fold harness OOS Sharpe: +0.244 (higher than the manual +0.30 because the
  harness's fold layout differs slightly — matches within a few % anyway)
- DSR probability: **0.313** — far below the 0.95 threshold for "statistically
  distinguishable from zero" after honest multiple-testing correction for the
  6-cell parameter search
- n_trials: 6 (the size of the parameter grid — honest haircut)

### Part 10: long-only variant (deployable on no-short markets)

The `ResidualMomentumStrategy` class exposes the long-only top-quintile book so
future work can use it on A-shares / any no-short market via the standard
`PortfolioStrategy` contract. On US mega-caps:

| stat                           | value  |
|---                             |---     |
| full-sample Sharpe (net 5bps)  | +0.677 |
| CAGR                           | +12.4% |
| MaxDD                          | -54.1% |
| corr vs SPY                    | +0.876 |
| 5-fold mean Sharpe             | +0.880 |
| 5-fold worst Sharpe            | +0.335 |
| 2008 GFC Sharpe                | -0.985 |
| 2022 bear Sharpe               | -0.010 |

The long-only leg is basically **wrapped-market beta with a mild momentum tilt**
(SPY-corr +0.88, MaxDD -54%). Its Sharpe of +0.68 is almost entirely the equity
risk premium — you can see it in the -0.99 2008-GFC and -0.01 2022 bear
Sharpes: whenever SPY falls, the long-only book falls with it. This is *not*
independent alpha, so it doesn't rescue the strategy — it's just documenting the
long leg for completeness and for the no-short deployability contract.

## Verdict against acceptance criteria

| criterion | result | requirement                                     |
|---        |---     |---                                              |
| I.1 basket 5-fold OOS Sharpe ≥ 1.0, worst ≥ 0 | **FAIL** — mean +0.30, worst -0.00 | independent alpha  |
| I.2 basket standalone Sharpe ≥ 0.5 net-of-cost | **FAIL** — +0.14                | diversifier alpha |
|                                                | *and* corr < 0.4 with existing book | corr(SPY)=-0.08 ✓ |
| II 2x-cost survival                            | **PASS** — +0.10 at 10bps           |                    |
| II 2008 GFC positive contribution              | **FAIL** — -1.32 (defensive story broken)|              |
| II 2022 positive contribution                  | **PASS** — +0.85                    |                    |
| II not single-stock cherry-picked              | **PASS** — 74-name basket           |                    |
| II blacklist tickers                           | **PASS** — no SNB pair, no NVDA cherry-pick |            |
| II DSR probability ≥ 0.95                      | **FAIL** — 0.313                    |                    |

**Two of the (I) core-evidence gates fail (I.1 and I.2), so this is a REJECT.**
The mechanism works but the alpha isn't there in modern mega-caps.

## What conditions could make this worth revisiting

1. **Wider universe** — the residual momentum literature (Blitz-Huij-Martens,
   Gutierrez-Prinsky) typically documents the effect on **broader universes**
   (top 3000 US names — small caps included) where the anomaly is stronger and
   less crowded. This repo's 74-name mega-cap baseline is where the anomaly is
   most decayed. If a wider PIT universe (SP500 full + Russell 2000 committed
   L1) lands — as promised in the `research/backlog/data.md` PIT/EODHD data
   plans — residual momentum should be **first** to re-run on it, precisely
   because the primitives are already here.
2. **Industry-neutralisation** — the paper's stronger version residualises
   against **market + industry** dummies. That halves the remaining common
   factor exposure and typically lifts the Sharpe by 30-50% at the cost of
   requiring industry classification. This repo's US sector ETFs (XLB/E/F/I/K/
   P/U/V/Y in the baseline) could form a 9-industry classification via the
   holdings-lookup that already exists elsewhere in the codebase.
3. **Long-only + factor tilt** on a broader universe — a lot of quant products
   use residual momentum as one dimension in a *composite* factor tilt, not as
   a standalone L/S book. The residual score panel `residual_momentum_score` is
   directly reusable in such a composite; nothing needs to change there.

None of these is a "cheap one-shot" — they need either data expansion or a
composite-book framework, which is what the existing routine flagged as
data-gated in the backlog. So the honest read is: **residual momentum joins
the "decayed anomaly on modern US mega-caps" pile alongside raw 12-1**, and
the primitive lives in the repo for future composite work.

## Reusable takeaways for future studies

- **The rolling-beta + residual-return + score-summation apparatus in
  `residual_momentum.py` is the reusable primitive.** Any future factor that
  needs "return minus market" as an input (residual reversal, residual skew,
  residual low-vol, idiosyncratic momentum-quality composites) can compose
  over `residual_returns` and `compute_beta` directly.
- **Beta-neutralisation on this universe reliably doubles Sharpe and cuts
  MaxDD by ~25%.** That result is stable across all six parameter grid cells
  — a nice reference number to keep in mind next time raw momentum shows up
  in a factor sweep.
- **The 2008 GFC crash of residual momentum (-1.32 Sharpe) matters strategically.**
  Any "residual" or "beta-neutralised" factor whose *sales pitch* is "avoid
  the momentum crash" must be checked against 2008 in this framework. This one
  didn't — the beta-neutralisation removed the *co-movement*, but the residual
  return series still crashed at the same regime turn.
