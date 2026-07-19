# Optimal Factor Timing in a High-Dimensional Setting — reproduction

Reproduction of **Lehnherr, Mehta & Nagel (2025)**, *"Optimal Factor Timing in a
High-Dimensional Setting"*, Financial Analysts Journal 81(2) (open access,
DOI 10.1080/0015198X.2025.2474385). Sourced from a 小红书 breakdown of the paper;
the paper itself is the primary reference.

> **Verdict — is it useful?** Yes, and directly propshop-relevant. The result is a
> *factor-rotation* book (gross exposure pinned to 1, only the mix between factors
> moves), it survives on large-caps (not a micro-cap artifact), and its whole thesis
> is that **shrinkage discipline** is what makes high-dimensional timing work out of
> sample — the same anti-overfitting culture this repo already enforces with
> purged-CV / DSR / PBO. It slots in as an `overlay`/`book`-stack idea.

## What the paper does (and where each piece lives in code)

The paper reframes dynamic factor timing as a **static** cross-sectional
mean-variance problem, then disciplines the high-dimensional estimate with three
stacked shrinkages.

| Paper step | This repo |
|---|---|
| Managed portfolio `G_{k,j,t} = X_{j,k,t-1}·F_{k,t}` (factor × lagged predictor); constant predictor ⇒ raw factor in the universe | `quant.factortiming.managed.build_managed` |
| Layer 1 — Ledoit-Wolf covariance shrinkage toward a scaled-identity target | `quant.factortiming.shrinkage.ledoit_wolf_identity` |
| Layer 2 — Kozak-Nagel-Santosh (2020) weight shrinkage `ŵ = (Σ̂ + (λ/T)·P)⁻¹ μ̂`, penalty **only** on the timing portfolios | `quant.factortiming.shrinkage.kns_weights` |
| Layer 3 — factor rotation: rescale implied per-factor weights so gross = 1 each period | `implied_factor_weights` + `rescale_rotation` |
| Expanding-window OOS; λ chosen yearly to max Sharpe over the **cumulative** validation blocks | `quant.factortiming.timing.run_factor_timing` |
| Factor return data (Fama-French) | `quant.data.factors` (new reusable source, below) |

`λ→∞` collapses to the static mean-variance book (raw factors only); `λ=0` is the
naive un-shrunk estimator. The realised monthly return is `(w·G_t)/gross_t` — the
rotation constraint applied at realisation.

## Results (real Ken French data, offline)

`uv run python research/factor_timing_nagel/reproduce.py` (numbers in
`reproduction_results.json`; chart in `oos_equity.png`):

| Config | Factors | Managed (KJ) | OOS window | **Timed** | Static MV | Equal-wt | **Naive (λ=0)** |
|---|--:|--:|---|--:|--:|--:|--:|
| base | 5 | 25 | 1988–2022 | **0.63** | 0.53 | 0.66 | 0.68 |
| high_dim_ff | 5 | 115 | 1980–2022 | **0.84** | 0.66 | 0.79 | **0.63** |
| **high_dim_spreads** | **20** | **1600** | **1987–2022** | **0.94** | 0.67 | 0.14 | **0.40** |

Annualized OOS Sharpe. The two high-dim rows reproduce the paper's headline, and the
**high_dim_spreads** row does it at the paper's own scale (KJ = 1,600 managed
portfolios, in the paper's 1,572–18,209 band):

- **Timing beats the static book** — 0.84 / 0.94 vs 0.66 / 0.67 (paper: 0.81 vs
  0.47), and beats equal weight.
- **Shrinkage is essential in high dimensions** — as KJ grows past the training
  length T (619 months), the un-shrunk **naive (λ=0)** book *collapses*: 0.63 at
  KJ=115, **0.40 at KJ=1,600** (below even the static book), while the shrunk timed
  book climbs to 0.94. In the low-dimensional **base** row (KJ/T ≈ 0.1) shrinkage is
  not yet decisive (naive ≈ timed) — exactly the paper's point that the shrinkage
  payoff is a high-dimensional phenomenon. This is the "without shrinkage the gains
  vanish" result on real data.

The `high_dim_spreads` factor book is **FF5+MOM plus 15 deep-history Ken French
Hi-Lo decile spreads** (B/M, OP, INV, E/P, CF/P, D/P, beta, net-issuance, accruals,
variance, residual-variance, size, momentum, short- and long-term reversal) — ~20
real anomaly factors from a free, reachable vendor, crossed with a wide
factor-specific predictor bank (own momentum/vol at many horizons + every factor
timed by every other factor's momentum and volatility).

## Scope honesty (what is faithful, what differs)

- **Faithful:** the managed-portfolio construction, all three shrinkage layers, the
  factor-rotation constraint, and the expanding-window / cumulative-validation OOS
  protocol are reproduced as described. Factors are the real Fama-French series.
- **Differs — predictors.** The paper combines macroeconomic predictors (yield-curve
  slope, credit spread, inflation) **and** each factor's long/short **valuation
  spread** (the B/M spread of HML's legs, etc.). The valuation spreads need
  CRSP/Compustat leg holdings and the deep macro history needs pre-1990 rate data —
  neither is available offline here. This reproduction therefore uses the predictors
  computable from the return series themselves (momentum/vol/reversal at several
  horizons + cross-factor momentum/vol). That is why the *level* isn't a
  digit-for-digit match; the qualitative result (timing > static; naive collapses in
  high dim) reproduces cleanly. The paper itself notes single-predictor-type timing
  is weak and the **combination** is what pays — a natural next step once the extra
  predictors are wired in.
- **Transaction costs** are not yet modelled (the paper's ~10bps Frazzini overlay).

## JKP 131-factor universe — wired, WRDS-gated

The paper's largest experiments use the **Jensen-Kelly-Pedersen (2023) 131-factor
library**. That vendor is now a first-class source, `JKPFactorSource`
(`quant.data.factors.sources.jkp_src`):

- `JKPFactorSource(country="usa", weighting="vw_cap").list_characteristics()`
  discovers the **166** available characteristic factors live from the JKP S3 bucket
  (the listing is public) — the universe tracks JKP rather than a hard-coded copy.
- `.fetch([...])` reads the per-factor monthly long-short return files. The USA
  return files are **entitlement-gated** (CRSP licensing → HTTP 403 anonymously), so
  `fetch` raises a typed **`JKPUnavailableError`** off-entitlement — the same
  "paved-but-dormant" pattern as the repo's `EODHDIndicatorSource`. The adapter is
  wired and correct; it flips on wherever the data is reachable (fornax / WRDS / a
  credentialed session) with **no engine change** — `factor_panel(jkp_ids, ...,
  source=JKPFactorSource())` → `build_managed` → `run_factor_timing`, giving the full
  1,572–18,209 managed-portfolio scale. The `high_dim_spreads` config above is the
  reachable-data stand-in that already reproduces the qualitative result at KJ=1,600.

## Macro predictors — wired, deep-history data-gated

The paper's second predictor family is **macroeconomic variables** (yield-curve
slope, credit spread, inflation). `build_default_predictors(factors, macro={...})`
accepts any common series and broadcasts it across all factors as a predictor (the
`term`/`credit`/... panels), so combining macro with the factor-specific predictors
is a one-liner. The committed reproduction uses factor-specific predictors only
because deep-history macro (pre-1990) needs FRED, which is blocked in this offline
sandbox (the repo's `quant.data.macro` layer supplies it on fornax / with a key).

## The new reusable data source — `quant.data.factors`

Factor returns are now a first-class, source-agnostic layer, mirroring
`quant.data.macro` one-for-one (`(factor_id, date) -> ret`, a decimal period return):

```
FactorReturnSource (vendor adapter)  ->  FactorReturnStore (git-friendly CSV)
        └ KenFrenchSource                        └ market_data/factors/<id>.csv
                                   -> load_factors / factor_panel (cache-first)
```

```python
from datetime import datetime, UTC
from quant.data.factors import factor_panel, FF5_TIMING_FACTORS
# wide date x factor decimal-return panel, fetched once then served from the cache
panel = factor_panel(list(FF5_TIMING_FACTORS), datetime(1965,1,1,tzinfo=UTC))
```

- **Vendor:** the Ken French Data Library (free, keyless). Adding the JKP library =
  a new field on `FactorSeries` + a new `FactorReturnSource` adapter; everything from
  `FACTOR_COLS` on is vendor-agnostic.
- **Cache-first & git-friendly:** each factor is one small `date,ret` CSV that
  delta-compresses in git, with a `.meta.json` fetch-envelope so a repeated window is
  served zero-network (same design as `MacroStore`).
- Tests: `tests/test_factor_returns_source.py` (network-mocked),
  `tests/test_factor_timing_engine.py` (engine math + OOS harness, synthetic).

## Reproduce

```bash
uv run python research/factor_timing_nagel/reproduce.py     # Sharpe table + JSON
uv run python research/factor_timing_nagel/make_chart.py    # oos_equity.png
uv run python -m pytest tests/test_factor_returns_source.py tests/test_factor_timing_engine.py
```
