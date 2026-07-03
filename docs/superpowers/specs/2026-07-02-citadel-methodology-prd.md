# Citadel-methodology PRD — from "a signal that passes DSR" to "a book you'd run"

**Date:** 2026-07-02
**Status:** DELIVERED — all five features (F1–F5) built, TDD'd, documented, shipped on branch
`execution-models` (PR #77). F1 `quant.risk` (factor_model/neutralize/exposures/optimize),
F2 `quant.model.ensemble`, F3 `quant.risk.attribution`, F4 `quant.experiment.capacity`, F5
`quant.risk.transient`; end-to-end capstone `research/citadel_pipeline_demo.py`. Deferred
refinements: GLS two-pass factor fit, a cvxpy inequality-QP optimizer.
**Owner loop:** autonomous architecture-refinement loop

## Why this document

The framework is already strong at *one* question Citadel obsesses over — **is a single
signal statistically real** (purged-CV + Deflated-Sharpe + PBO, an event-driven execution
gate, a maker/taker cost model, a survivorship-free PIT data layer, an experiment ledger).
That is the "research business" foundation (Griffin: Citadel "is in the research business,"
employing as many researchers as traders — [S&P Global podcast](https://www.spglobal.com/en/research-insights/podcasts/leaders/ken-griffin-on-building-citadel-ai-and-independent-thinking)).

What we lack is everything *between* "a signal cleared the gate" and "a portfolio you would
actually run": a **factor risk model**, **neutralization at construction**, **weak-signal
ensembling**, **risk/PnL attribution**, and **capacity/decay-aware promotion**. Those are
precisely the layers Citadel treats as core, not optional. This PRD names them, ranks them by
leverage, and sequences them into buildable features. It is the north star for the
architecture-refinement loop; each feature below graduates to its own dated design spec and a
TDD build.

## Sourced principles (what Citadel actually does)

Distilled from public interviews, the Risk.net "Hedge Fund of the Year: Citadel" profile, the
Google Cloud case study, and Peng Zhao's Milken/Bloomberg remarks. `[SECONDARY]` = analyst/press
corroboration; `[INDUSTRY-GENERAL]` = pod-shop practice, not Citadel-confirmed.

| # | Principle | Source |
|---|---|---|
| P1 | **Research *is* the firm** — as many researchers as traders; architected around research | [S&P Global podcast](https://www.spglobal.com/en/research-insights/podcasts/leaders/ken-griffin-on-building-citadel-ai-and-independent-thinking) |
| P2 | **Study winners as rigorously as losers** — edge is understanding what worked, not just post-mortems | [S&P Global podcast](https://www.spglobal.com/en/research-insights/podcasts/leaders/ken-griffin-on-building-citadel-ai-and-independent-thinking) |
| P3 | **Price-first**: model fair price, then engineer to trade near it at scale | [Bloomberg — Zhao at Milken](https://www.bloomberg.com/news/articles/2023-05-02/citadel-securities-zhao-says-ai-frees-humans-for-bigger-tasks) |
| P4 | **Data ownership**: each researcher owns a data modality end-to-end, continuously upgrading its quality | [Citadel GQS](https://www.citadel.com/what-we-do/global-quantitative-strategies/) |
| P6 | **Alpha capture**: external + internal *ideas* normalized into systematic signals ("Alpha League", 2008→) | [Hedgeweek](https://www.hedgeweek.com/citadel-expands-quant-platform-with-new-hedge-fund-signal-sharing-initiative/) |
| P7 | **Proprietary risk factor model under constant review** — back-check predicted vs. realized risk | [Risk.net](https://www.risk.net/awards/7955800/hedge-fund-of-the-year-citadel) |
| P8 | **Transient/orthogonal factors**: when a new structural driver emerges, fit an orthogonal factor, admit it only if it explains *new* variance | [Risk.net](https://www.risk.net/awards/7955800/hedge-fund-of-the-year-citadel) |
| P9 | **Beta/factor neutrality is mandatory** — strip market/factor themes, keep only idiosyncratic bets; position/ETF caps | [Risk.net](https://www.risk.net/awards/7955800/hedge-fund-of-the-year-citadel) |
| P10 | **Attribution matters as much as the risk number** — decompose risk/PnL by dimension; fast multi-stress scenarios | [Risk.net](https://www.risk.net/awards/7955800/hedge-fund-of-the-year-citadel) |
| P11 | **Vol budgets + hard drawdown limits per PM** — breach forces de-risk | [Risk.net](https://www.risk.net/awards/7955800/hedge-fund-of-the-year-citadel) |
| P13 | **Massively-parallel, queue-free research** — >1M cores; hours→seconds | [Google Cloud](https://cloud.google.com/transform/citadel-securities-reimagine-quantitative-reseach-cloud-scale-speed) |
| P14 | **Cost-per-research-hour** is the tracked efficiency metric | [Google Cloud](https://cloud.google.com/transform/citadel-securities-reimagine-quantitative-reseach-cloud-scale-speed) |
| P15 | **Test against real past events + simulated regimes** | [Google Cloud](https://cloud.google.com/transform/citadel-securities-reimagine-quantitative-reseach-cloud-scale-speed) |
| P16 | **C++ latency path; q/kdb for tick data** | [efinancialcareers](https://www.efinancialcareers.com/news/citadel-securities-c-26) |
| P17 | **Execution = measurable price improvement vs. NBBO**, maker/taker economics | [Citadel Securities best-ex response](https://www.citadelsecurities.com/wp-content/uploads/sites/2/2023/03/Citadel-Securities-Response-to-the-Best-Execution-Proposal-Final.pdf) |
| P18 | **"One firm"**: centralized data/risk/execution/capital; a quant fund *on shared rails* | [Citadel GQS](https://www.citadel.com/what-we-do/global-quantitative-strategies/) |
| P19 | **Capital follows performance** — meritocratic; losers cut, winners funded | [Citadel — Griffin bio](https://www.citadel.com/who-we-are/leadership/kenneth-c-griffin/) |

Industry-general scale references (the *why* behind weak-signal ensembling): a book of ~500
signals at Sharpe ≈ 0.3 with low mutual correlation combines to Sharpe > 2.0; **capacity beats
raw Sharpe** ("$0.8 @ $5B beats $1.5 @ $100M"); WorldQuant's ~4M live signals is the canonical
scale reference. `[INDUSTRY-GENERAL]`

## Current state (do not rebuild)

- **Data:** PIT survivorship-free (`SP500Universe`, `cn_panel`), quality audit (`data/quality.py`).
- **Statistical gate:** `run_experiment` chokepoint — purged-CV, Deflated-Sharpe, PBO, truncation,
  trade_mode; dual-gate promotion (`experiment/promotion.py`: research **AND** execution).
- **Execution:** maker/taker cost model (`backtest/execution.py`), event-driven backtest
  (`backtest/nautilus_engine.py`), Corwin-Schultz + impact (`backtest/costs.py`, `slippage.py`).
- **Portfolio (heuristic):** `portfolio/construction.py` (**unconstrained** `mean_variance` = Σ⁻¹μ,
  `vol_target`, `risk_parity`, `turnover_blend`), `sizing.py` (position/gross caps), `sleeves.py`
  (return-stream combiner), `risk_overlay.py` (drawdown guard), `covariance.py` (sample + Ledoit-Wolf).
- **Alpha:** `alpha/cross_section.py`, `model/combine.py` (`rank_ic`, `ic_weights`, `rolling_ridge`,
  `equal_weight`), generic `alpha/features.py:neutralize(panel, by)` — **but no sector/style factor
  data feeds it**.
- **Ops:** experiment ledger (`experiment/ledger.py`), `quant scoreboard`, market-structure
  constraints (`core/market_structure.py`).

## The gap, ranked by leverage

Both the Citadel research and the repo audit converge on the same five. Each is a feature with a
problem, requirements, an acceptance bar, and a design sketch. Build in order — later features
depend on earlier ones.

### F1 — PIT multi-factor risk model + neutralizing constrained optimizer  *(highest leverage; unlocks F2–F5)*

**Problem.** We can say a signal is real, but not *what it is betting on*. `mean_variance` is
unconstrained Σ⁻¹μ; there is no factor structure, so we cannot neutralize sector/style, cap factor
exposure, or leave "only idiosyncratic bets" (P9). This is the single biggest layer between DSR and
a runnable book.

**Requirements.**
- A **PIT factor model**: exposures `B` (dates×names×factors) for style factors
  (size, value, momentum, low-vol, beta, liquidity) + sector dummies, built causally from data we
  already have; factor covariance `F` and specific risk `D`; portfolio ex-ante risk `w'(BFB'+D)w`.
- A **neutralization transform** usable as a `construct=`-compatible hook: residualize a raw
  signal / weight panel against chosen factors (extends `alpha/features.py:neutralize`).
- A **constrained optimizer**: maximize `wᵀα` (or Σ⁻¹μ direction) s.t. factor-exposure caps,
  turnover budget, gross/position caps. Dependency-light analytic solution for equality constraints;
  optional `cvxpy` path behind a feature flag (keep core deps clean).

**Acceptance.** Unit tests: recovered exposures match a synthetic factor DGP; `BFB'+D`
reconstructs a known covariance within tolerance; the optimizer respects every constraint (property
tests). Research bar: a neutralized version of an existing cross-sectional factor shows **lower
factor exposure at equal-or-better OOS net Sharpe** through `run_experiment` (net of costs).
Strictly causal — must clear the truncation-invariance gate.

**Design sketch.** `src/quant/risk/factor_model.py` (`FactorModel.fit(panel) -> exposures/F/D`,
`.risk(w)`, `.decompose(w)`); `src/quant/risk/neutralize.py` (`neutralize_signal`, `ConstructFn`);
`src/quant/portfolio/optimize.py` (`constrained_max_alpha`). Feeds F3 (attribution reuses `B`).

### F2 — Alpha-combination / ensembling layer (decorrelation + shrinkage)

**Problem.** Gates vet signals *one at a time*; Citadel/WorldQuant edge is **combining many weak,
low-correlation signals** (P6; the 0.3s→>2.0 arithmetic). Our scoreboard lists individual survivors
but nothing turns them into one book.

**Requirements.** Estimate the survivor signals' covariance (Ledoit-Wolf shrinkage, reuse
`covariance.py`); blend into one target-weight panel with decorrelation weighting; feed the blended
book straight into `run_experiment` and the dual gate. Reuse/extend `model/combine.py`, don't fork.

**Acceptance.** Given N synthetic signals of known IC and correlation, the combiner's realized IC
≥ best single signal and matches the shrinkage-optimal weighting within tolerance. On real
survivors, the combined book's OOS net Sharpe ≥ the best constituent and DSR-passes.

**Design sketch.** `src/quant/model/ensemble.py` (`combine_signals(signals, method=...)`), wired to
the scoreboard so "promote the *book*, not just the signal" becomes a first-class action.

### F3 — Risk / PnL attribution (first-class output)

**Problem.** "Attribution matters as much as the number" (P10); "study your winners" (P2). The
ledger records *whether* a strategy passed, never *what it was betting on or why it worked*.

**Requirements.** Decompose realized returns and ex-ante risk into **factor vs. specific**, and by
sector/name, reusing F1's `B`. A TCA decomposition of realized cost (spread / impact / timing) on
top of the execution model. Attach the decomposition to each ledger run so the scoreboard shows
factor-vs-idiosyncratic PnL, not just Sharpe.

**Acceptance.** On a synthetic book with a planted factor tilt, attribution recovers the tilt's PnL
share within tolerance; factor + specific PnL sums to total. A `quant attribute` CLI / scoreboard
column renders it.

**Design sketch.** `src/quant/risk/attribution.py` (`decompose_pnl`, `decompose_risk`),
`src/quant/backtest/tca.py`; ledger schema gains optional attribution columns (schema-tolerant
`union_by_name`, matching the existing pattern).

### F4 — Capacity / turnover / decay in the promotion funnel

**Problem.** We gate on statistical reality; Citadel gates equally on **deployable capacity,
turnover-adjusted efficiency, and edge decay** (P11; "$0.8 @ $5B beats $1.5 @ $100M"; efficiency
scales hyperbolically as turnover falls). A high-Sharpe, tiny-capacity, fast-decaying signal should
*not* outrank a durable one.

**Requirements.** Add to `experiment/promotion.py`: a capacity estimate (from ADV/liquidity in
`data/liquidity.py` + gross), a turnover-adjusted net-edge metric, and an **out-of-sample decay /
half-life** check (rolling-window Sharpe trend) — echoing the alpha-zoo "decay test as the last
gate" finding. Capital-follows-performance ranking = capacity-$ × net edge, not raw Sharpe.

**Acceptance.** A synthetic fast-decaying signal is demoted below a durable equal-Sharpe one; a
tiny-capacity signal is capacity-flagged. Promotion decisions become reproducible from the ledger.

**Design sketch.** Extend `Candidate`/`promote` with `capacity_usd`, `turnover_eff`, `half_life`;
a `decay_gate` alongside DSR/PBO.

### F5 — Transient-factor / regime-driver detector

**Problem.** Citadel builds an **orthogonal factor** when a new structural driver emerges and admits
it only if it explains *new* variance (P8). Our factor set (F1) would otherwise be static.

**Requirements.** Given the F1 residuals, detect an emerging common driver (e.g. PCA on residual
returns, or a macro-conditioned factor from `macro/`), fit it orthogonal to existing factors, and
admit it only if it raises out-of-sample explanatory power. Reuse the macro regime layer.

**Acceptance.** On data with a planted regime-shift factor, the detector proposes an orthogonal
factor that raises OOS R² of the risk model; on data without one, it proposes nothing (no false
positives on noise).

**Design sketch.** `src/quant/risk/transient.py` (`propose_transient_factor(residuals) -> Factor | None`).

## Sequencing & dependencies

```
F1 (risk model + optimizer)  ──►  F3 (attribution reuses B)
      │                           ▲
      ├──► F2 (ensembling)        │
      └──────────────────────────┴──►  F5 (transient factors, on F1 residuals)
F4 (capacity/decay promotion) — independent, can land any time
```

Build order: **F1 → F4 (parallel) → F2 → F3 → F5.** F1 is the keystone. F4 is independent and
cheap, so it can land alongside F1.

## Non-goals (explicitly out of scope for a personal research framework)

- **P13/P16 industrial infra** — >1M-core queue-free fabric, a C++/kdb latency path. We keep the
  Python research path; the fornax remote + workflow fan-out is our "parallel research" analogue.
- **Real-time message-bus risk (P12)** and live NBBO price-improvement execution (P17) — we are
  research-grade, not a live market maker. The maker/taker cost model already captures the economics
  we need for backtests.
- **Alpha-capture human intake (P6)** as an org process — but F2's combiner is the *technical*
  substrate that would ingest external signals if we ever had them.

## Definition of done (per feature)

TDD throughout (test-first, watch it fail). Each feature ships: the module + tests (mypy-strict,
ruff-clean, full suite green), a dated design spec in `docs/superpowers/specs/`, a concept/reference
page wired into `mkdocs.yml` nav with a mermaid design graph and class/API doc, and — where the
feature makes a strategic claim — a `research/` demo run through the gated chokepoint. The
architecture-refinement loop advances one feature at a time and never leaves half-built code on a
green-required branch.
