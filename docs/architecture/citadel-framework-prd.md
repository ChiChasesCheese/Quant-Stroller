# PRD — A Citadel-style quant trading framework

> **Status:** draft / living document · **Owner:** framework architecture ·
> **Sourced from:** `research/citadel_framework_research.md` (six web-research
> briefs on Citadel, Millennium, Two Sigma, D.E. Shaw, RenTech, Man Group, AQR,
> WorldQuant + the published anti-overfitting literature).
>
> This PRD translates the *organizing principles* of an elite multi-manager quant
> platform into concrete, testable architecture for **this** repository — a thin
> Python glue layer over yfinance/ccxt/NautilusTrader/DuckDB. It is a map of where
> we already embody those principles, where the gaps are, and the prioritized,
> TDD-able work to close them. It is **not** an attempt to clone Citadel's
> nanosecond execution stack; we adopt the *architecture*, not the hardware.

## 1. Vision

Build the research-and-validation core of a Citadel-style platform: **many
independent alpha "pods," a central risk layer that is superordinate to any single
pod, dynamic capital allocation keyed on performance, and an honest statistical
funnel that kills bad ideas fast.** The product is not one strategy — it is the
*machine* that manufactures, risk-budgets, and combines many low-correlation
strategies, and refuses to let an overfit or un-executable one through.

### The one principle everything hangs off

Citadel's stated division of labor (corroborated across every source):

> *"The firm provides infrastructure, capital, and risk oversight. The pod
> provides the alpha. Everything flows from that division."*

| Function | Owner at Citadel | Our seam today |
|---|---|---|
| Alpha generation | Pods / PMs (autonomous) | `Factor` / `Strategy` ABCs, `quant.alpha.*` |
| **Risk** | Central PCG, CEO-reporting, independent veto | `execution.risk.RiskManager`, `portfolio.risk_overlay`, `execution.protections` — **scattered, not central** |
| Capital allocation | CIO office, Sharpe/drawdown/correlation-keyed | **missing** |
| Execution | Centralized, shared | `broker.BrokerRouter`, `NautilusEngine` |
| Data / tech | Central platform team, PIT, data-as-code | `data.*`, `BarStore`, PIT `SP500Universe`, `market_data/` |
| "Is the edge real" gate | Statistical (PBO/DSR/t>3) | `experiment.run_experiment` — **already best-in-class** |

The thesis of this PRD: **we already have a world-class statistical kill-switch
(the gates) and clean data/alpha seams; the missing pillar is the central, two-tier
risk + dynamic capital-allocation layer that turns a pile of independent signals
into a Citadel-style *book*.**

## 2. What we already get right (don't rebuild)

Honest accounting first — the research validates large parts of the existing design:

- **The statistical gate is the published elite-fund standard.** `run_experiment`
  runs purged/embargo cross-validation, the **Deflated Sharpe Ratio**, and crowding
  detection. These are exactly the methods Bailey/López de Prado/Harvey-Liu-Zhu
  prescribe (DSR, PBO/CSCV, t>3 factor hurdle). No off-the-shelf backtest lib does
  this — it is our genuine differentiator. *(`experiment/harness.py`, `experiment/gates.py`)*
- **Two-gate promotion mirrors the industry funnel.** Vectorized research filter →
  realistic event-driven execution is the documented "history vs today" two-world
  split. `promote()` encodes *confirmed = research AND execution* as code.
  *(`experiment/promotion.py`)*
- **Point-in-time / survivorship-free data is the non-negotiable correctness layer**
  and we have it: `SP500Universe`, `sp500_close_panel`, CN `pre_close` total-return
  adjustment, `audit_bars`. The research quantifies the cost of getting this wrong
  (survivorship inflates equity backtests 1–4%/yr; PIT can flip a factor's sign).
- **Libraries-over-frameworks glue philosophy** matches Jane Street's stated ethos;
  **mypy-strict + ruff + 100 tests-as-spec** matches the "identical quality bar"
  engineering culture.
- **Risk primitives exist** — `vol_target`, `drawdown_guard`, `risk_parity`,
  `mean_variance`, `combine_sleeves`, `ProtectionManager`. They are correct and
  causal. They are just **not composed into a central book-level engine.**

## 3. Gap analysis

| # | Gap | Citadel principle it serves | Evidence |
|---|---|---|---|
| G1 | **No central, two-tier risk engine.** Pod-level and firm-level limits are not modeled together; risk lives as disconnected utilities. | Independent central risk, superordinate to PMs; per-pod AND firm-aggregate limits simultaneously | PCG reports to CEO; runs pod + firm tiers in real time |
| G2 | **No dynamic capital allocator.** Sleeves are combined by static/rolling inverse-vol; capital is never *cut* from a drawing-down pod or *added* to a high-Sharpe one. | Capital flows to high-Sharpe, uncorrelated pods; limit-breachers are cut | Millennium 5%→50% cut, 7.5%→terminate; CIO reallocates by Sharpe/DD/correlation |
| G3 | **Drawdown stop-out is per-strategy only.** `drawdown_guard` de-risks one return stream; there is no book-level, two-step (de-risk → terminate) pod stop-out. | The automatic 5%/7.5% kill that removes human conviction from risk | Millennium's algorithmic stop-out |
| G4 | **No factor-exposure budgeting.** We neutralize inside individual factors but don't measure/cap a book's net factor exposure (beta/size/momentum) centrally. | Maximize idiosyncratic risk, minimize factor risk; cross-pod crowding | Citadel PCG factor-neutrality; crowding |
| G5 | **Alpha combination is ad-hoc.** `combine_sleeves` does inverse-vol; no bounded-weight / breadth-aware blend; the Fundamental Law (IR=IC·√Breadth·TC) is not made explicit. | Combine many low-correlation alphas; breadth is the edge | WorldQuant 4M alphas @15.9% corr; bounded regression; Grinold-Kahn |
| G6 | **No sim-vs-live reconciliation / drift monitoring.** Two gates share a cost basis but we don't track realized-vs-paper drift or alpha decay. | Observability; alpha decay is a robust empirical property | Two Sigma/Citadel drift monitoring |
| G7 | **Docs lack a single architecture reference** — design graphs, API reference, and class-definition docs are spread across prose pages; some are stale (e.g. `architecture-and-data-flow.md` still names retired VBT/BT engines). | Reproducible, legible research platform | mkdocs site |

## 4. Target architecture

The Citadel-style book as a layered pipeline, **every layer causal and gated**:

```
        Pods (alpha units)              Central risk & capital            Firm book          Validation
  ┌──────────────────────────┐   ┌──────────────────────────────┐   ┌──────────────┐   ┌─────────────┐
  │ Pod = Factor/Strategy     │   │  RiskEngine (two-tier)        │   │ aggregate     │   │ run_experiment│
  │  → return / weight stream │──▶│   • per-pod drawdown stop-out │──▶│ firm return / │──▶│  gates       │
  │  (G10 FX value, PEAD, …)   │   │     (5% de-risk, 7.5% kill)   │   │ weight panel  │   │ (DSR/PBO/    │
  │                            │   │  CapitalAllocator             │   │               │   │  purged-CV)  │
  │  N independent, low-corr   │   │   • Sharpe/DD/correlation-    │   │ → equity      │   │ NautilusEngine│
  │                            │   │     keyed dynamic weights     │   │               │   │  (execution) │
  └──────────────────────────┘   │   • firm gross/net + factor   │   └──────────────┘   └─────────────┘
                                   │     budget caps              │
                                   └──────────────────────────────┘
```

New module: **`quant.portfolio.allocation`** — the central risk + capital layer
(G1/G2/G3), composing the existing `risk_overlay`, `construction`, `sleeves`
primitives rather than replacing them. It is a *research-side* construct (pure,
causal pandas) so its output flows straight into `run_experiment`'s gates — a
leaky allocator fails the truncation gate exactly like a leaky signal does.

### Key design rules (non-negotiable, enforced by tests)

1. **Causality.** Every allocation/risk decision on day *t* uses only information
   through *t−1*. Mirror the `vol_target`/`drawdown_guard` lag-one-day convention.
2. **Composability.** The allocator returns a return/weight stream that is a valid
   `run_experiment` input — the book is gated like any signal.
3. **Two tiers, always.** Pod limits and firm limits are evaluated together; a pod
   can be within its own limits yet trimmed by a firm-aggregate cap.
4. **No hidden state in research.** Capital weights are a deterministic function of
   the input return panel; no global mutation (production locks stay in
   `ProtectionManager`, which is the live-side stateful analog).

## 5. Epics & testable requirements

Acceptance bar for every code epic: **green `uv run pytest` + `ruff check` + `ruff
format --check` + `mypy src`**, tests written first (TDD), causality covered by an
explicit "future bar cannot move today's decision" test.

### EPIC A — Central two-tier `RiskEngine` (G1, G3, G4)  ·  *priority 1*
- **A1 `PodRiskLimits`** dataclass: a de-risk threshold (e.g. 0.05), a kill threshold
  (e.g. 0.075), a de-risk scale, and a gross cap. *(As built:* `derisk_drawdown` /
  `kill_drawdown` / `derisk_scale` / `relock`*; the firm gross cap is a separate
  `cap_gross(..., max_gross=…)` argument, not a `PodRiskLimits` field.)*
- **A2 `pod_stopout(returns, limits)`** → causal exposure multiplier per pod:
  `1.0` normally, scaled toward `0.5` past the de-risk threshold, `0.0` (and
  *latched* — terminated for the rest of the sample) past the kill threshold.
  - *Test:* a pod breaching 7.5% peak-to-trough never re-enters; one breaching 5%
    is halved; a future return cannot un-trigger a past kill (causality).
- **A3** gross/net exposure series *(as built:* `gross_exposure(weights)` / `net_exposure(weights)`*)*;
  **A4 `cap_gross(weights, *, max_gross)`** scales the whole book down (never up) when
  aggregate gross exceeds the cap.
- **A5 (factor budget, optional)** the measurement shipped as `factor_risk.factor_exposures`
  (betas / alpha / R² / idiosyncratic vol — `FactorExposure`); the *cap* that trims book
  exposure to a supplied factor panel remains an optional, not-yet-built plan item.

### EPIC B — Dynamic `CapitalAllocator` (G2, G5)  ·  *priority 1*
- **B1 `rolling_sharpe_weights(returns, window)`** — causal, lag-one capital weights
  proportional to each pod's trailing Sharpe (floored at 0 — no negative allocation).
- **B2 `correlation_penalty`** — down-weight pods that are redundant with the book
  (de-correlation is the product); compose with B1.
- **B3 `allocate(pod_returns, limits, *, scheme)`** — the top-level entry: apply
  pod stop-outs (A2) → capital weights (B1/B2) → firm gross cap (A4) → firm return
  series. Returns both the firm return stream and a per-pod weight panel for audit.
  - *Test:* zero-capital to a killed pod; weights sum to the gross budget; combining
    N uncorrelated equal-Sharpe pods raises Sharpe ≈ √N (the breadth law, B-tested
    on synthetic streams).
- **B4** thin docs hook: `diversification_report` extended to show realized breadth
  (IR / IC·√N) so the Fundamental Law is observable, not just asserted.

### EPIC C — Book → gates integration (G1, validation)  ·  *priority 2*
- **C1** an end-to-end research script (`research/citadel_book_e2e.py`, not committed
  to main) running real sleeves (FX value + PEAD + low-vol) through `allocate()` →
  `run_experiment`, proving the book clears the gates with an honest verdict.
- **C2** a `Candidate`-style adapter so a *book* (not just a single signal) can go
  through `promote()`'s dual gate.

### EPIC D — Sim-vs-live reconciliation + drift (G6)  ·  *priority 3*
- **D1** `experiment.reconcile(paper_returns, live_returns)` → tracking-error /
  drift / alpha-decay summary; a structured record for the ledger.
- *(Deferred: real-time observability is a live-trading concern beyond the research core.)*

### EPIC E — Architecture documentation site (G7)  ·  *priority 2, parallelizable*
- **E1** This PRD on the site (done) + a `citadel-framework.md` concept page (zero-base,
  per `docs/ideas/_template.md`: assume no finance background, link don't repeat).
- **E2** A **design-graph** page: mermaid diagrams of the layer pipeline, the two-gate
  funnel, and the data flow — replacing the ASCII art and fixing the stale engine names.
- **E3** **API + class-definition reference**: mkdocstrings-style auto-docs for the four
  ABCs + the new `allocation` module (signatures, dataclasses, contracts in one place).
- **E4** Wire all pages into `mkdocs.yml` nav; `uv run --extra docs mkdocs build --strict`
  must stay green (zero broken internal links).

## 6. Roadmap (loop-friendly, each step independently shippable)

1. ✅ **PRD + research brief committed** — the durable plan + sources.
2. ✅ **EPIC A** (`pod_stopout` + two-tier gross cap, TDD) — the central per-pod/firm risk layer.
3. ✅ **EPIC B1/B3** (`rolling_sharpe_weights` + `allocate`, TDD) — dynamic Sharpe-keyed allocation.
   *(B2 correlation penalty + A5 factor budget still open.)*
4. ✅ **EPIC E2/E3** (partial) — design graphs + API/class reference for the pod book on the
   site ([the pod book](citadel-pod-book.md)); stale engine names in the data-flow concept fixed.
5. ✅ **EPIC C** — `gate_book` runs a book's combined firm return through the deflated-Sharpe
   gate + a real-diversification check (the statistical kill applied to the book).
6. ✅ **EPIC B2** — `correlation_penalty` + `allocate(decorrelate=True)`: capital tilts toward
   pods that diversify the book, away from redundant ones (de-correlation as the product).
7. ✅ **EPIC A5** — `quant.portfolio.factor_risk` (`rolling_beta`, `beta_hedge`): neutralize a
   book's broad factor exposure, keeping the idiosyncratic return (Citadel's construction goal).
8. ✅ **EPIC D** — `quant.experiment.reconcile` (`reconcile` → `ReconcileResult`): sim-vs-live
   tracking-error / mean-drift / Sharpe-decay / hit-rate, so a deployed edge is monitored
   against the paper stream it was promoted on (pure function — no live feed needed to test).

All core PRD epics (A, B, B2, C, A5, D) are implemented, test-first — and the framework was
then extended until it covers **every Citadel practice the research brief documents, across all
five separated concerns**. Delivered on this branch beyond the core epics, grouped by concern:

- **Alpha generation & breadth** — the bound-each-alpha blend `construction.bounded_max_sharpe`
  + its causal wrapper `construction.rolling_alpha_blend`; and the **Fundamental Law of Active
  Management made explicit** (`quant.alpha.breadth`): `information_coefficient` (skill),
  `transfer_coefficient` (implementation efficiency — alpha lost to constraints), and
  `fundamental_law` (`IR = TC·IC·√Breadth`). **This closes gap G5 / item B4** — breadth is now
  *computed*, not merely asserted.
- **Portfolio construction** — **Hierarchical Risk Parity** `construction.hierarchical_risk_parity`
  (López de Prado: tree-cluster → quasi-diagonalize → recursive bisection, no covariance
  inversion); **diversification accounting** `construction.risk_contributions` /
  `effective_number_of_bets` / `diversification_ratio` ("diversification is the product",
  quantified).
- **Capital allocation (leverage)** — **growth-optimal Kelly sizing** `quant.portfolio.kelly`
  (`kelly_fraction`, `kelly_weights` = `Σ⁻¹μ`, `kelly_growth_rate`); the heuristic
  Sharpe-proportional pod weighting in `allocate` gains its growth-rate-optimal sibling.
- **Risk** — pod-replacement lifecycle `PodRiskLimits(relock=N)`; bounded-weight concentration
  cap `construction.cap_weights` + `allocate(max_weight=…)`; **VaR / Expected Shortfall**
  `portfolio.risk_metrics` (surfaced in `BookResult.detail` as `var_95`/`es_95`); the **stress
  battery** `backtest.regime.stress_report` (per-crisis VaR/ES); **multi-factor risk
  decomposition** `factor_risk.factor_exposures` → `FactorExposure` (betas / alpha / R² /
  idiosyncratic vol — the central-risk exposure view, beyond A5's `rolling_beta`/`beta_hedge`).
- **Execution (cost-aware trading)** — **Almgren-Chriss optimal execution**
  `execution.optimal_execution` (`optimal_execution_trajectory` → `ExecutionSchedule`) for a
  single large order, and **Gârleanu-Pedersen dynamic trading** `portfolio.dynamic_trading`
  (`gp_trade_rate`, `gp_aim_scale`, `gp_position_path`) for multi-period portfolio trading —
  the principled, cost-derived cousin of `turnover_blend`, constants verified against the paper.
- **Validation / anti-overfitting** — the multiple-testing line is now complete: **Combinatorial
  Purged CV** `splits.combinatorial_purged_split` + `n_backtest_paths` (OOS as a distribution of
  `C(N-1,k-1)` paths); all three inversion legs `stats.breakeven_sharpe` / `max_trials` /
  **`minimum_backtest_length`**; and the **Harvey-Liu per-test haircut** `stats.haircut_sharpe`
  → `HaircutResult` (alongside the Deflated-Sharpe order-statistic view). `gate_book` records its
  verdict to the honest ledger (shows in `scoreboard`).
- **Operability & proof** — exposed through the package front doors (`quant.alpha` /
  `quant.portfolio` / `quant.experiment`) and a `quant book` CLI; **empirically proven on real
  committed data** (`research/citadel_book_e2e.py`: 3 correlated equity sleeves REJECT; adding
  one uncorrelated gold-trend sleeve flips it to PASS); and the additions are proven to
  **interoperate end-to-end** (`tests/test_alpha_to_book_integration.py`: IC → law → Kelly →
  diversification → CPCV → minBTL/haircut). All survived an **adversarial multi-agent review**
  (four edge-case bugs found and fixed test-first; the older core layers re-reviewed clean).

Remaining open item in `research/BACKLOG.md`: wiring reconciliation into the ledger once a live
feed exists (genuinely blocked on live execution, not buildable from the research core).

Implemented modules (all test-first; full suite green; mypy-strict + ruff + mkdocs-strict clean):
`quant.alpha.breadth` · `quant.portfolio.allocation` · `quant.portfolio.construction`
(cap/blend/HRP/diversification) · `quant.portfolio.kelly` · `quant.portfolio.dynamic_trading` ·
`quant.portfolio.factor_risk` · `quant.portfolio.risk_metrics` · `quant.experiment.book` ·
`quant.experiment.reconcile` · `quant.experiment.stats` (inversions + haircut) ·
`quant.experiment.splits` (CPCV) · `quant.backtest.regime.stress_report` ·
`quant.execution.optimal_execution`. See the [Pod book](citadel-pod-book.md) page for the
allocation-layer API + class reference, and [Research discipline + sizing](citadel-research-and-sizing.md)
for the design graph + API + class definitions of the signal → validation → sizing → execution chain.

## 7. Non-goals

- **No nanosecond execution / FPGA / colocation.** We adopt OMS/EMS *separation* and
  a mandatory pre-trade risk gate as architecture; the latency tech is out of scope.
- **No clone of proprietary internals** (exact limits, kdb+ stack). We use the
  *documented architecture*; numeric limits (5%/7.5%) are configurable defaults, not
  claims about Citadel's negotiated per-PM thresholds.
- **No new heavy dependencies.** The allocation layer is pure numpy/pandas, consistent
  with the repo's "thin glue" philosophy.

## 8. Acceptance criteria (definition of done for the framework slice)

- A book of ≥3 independent sleeves runs through `allocate()` → `run_experiment` and
  receives an honest PASS/REJECT, with pod stop-outs and dynamic capital visible in
  the per-pod audit panel.
- Every new module is causal (explicit lookahead test), mypy-strict clean, and covered
  by tests-as-spec mirroring an existing test file.
- The site documents the architecture in one place — design graph + API + class
  definitions — and `mkdocs build --strict` is green.

## 9. References

Full sourcing in `research/citadel_framework_research.md`. Primary anchors: Citadel
PCG / pod structure (citadel.com, navnoorbawa, hedgefundinsight); Millennium 5%/7.5%
stop-out (techinterview, confluencegp); Citadel cloud research platform (Google Cloud
blog, 1M+ cores); the anti-overfitting toolkit (Bailey & López de Prado DSR; Bailey
et al. PBO/CSCV; Harvey-Liu-Zhu t>3); portfolio construction (Grinold-Kahn Fundamental
Law; Kakushadze bounded regression; López de Prado HRP; Maillard-Roncalli-Teiletche
ERC); execution (Almgren-Chriss; Gârleanu-Pedersen; square-root impact).
