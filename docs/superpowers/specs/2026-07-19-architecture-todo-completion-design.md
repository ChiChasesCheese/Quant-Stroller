# Architecture TODO completion — implementation spec (design only, no code)

_2026-07-19. Status: IMPLEMENTED — all six landed following this spec's build order: `qs-lcp`
Roll (#368), `qs-2al` CPCV-PBO (#370), `qs-tnc` GP matrix (#371), `qs-s9g` mean-CVaR (#369),
`qs-2xm` factor-budget cap (#372), `qs-l5z` turnover-QP (#373). §0.1 resolved as **option B**:
`cvxpy>=1.5` behind the optional `[opt]` extra, lazily imported, QP tests skip without it; the
POCS / projection default paths stay dependency-free. Scope: the six retired `citadel-framework-todo.md` gaps, now beads
`qs-tnc` / `qs-l5z` / `qs-2al` / `qs-2xm` / `qs-s9g` / `qs-lcp` (see PR #355). This document
supplies, per item: the gap, evidence-grade sources, a concrete implementation design (files +
signatures + algorithm + solver/deps), **strict acceptance criteria**, and an **e2e test**. It
deliberately stops at the design line — no implementation here. Broader roadmap: the HF×AI
gap-plan epic `qs-1yp` (G4 research-gates / G5 microstructure overlap these items)._

## 0. Cross-cutting decisions (settle before any ticket)

### 0.1 Solver dependency (blocks qs-l5z, qs-2xm, qs-s9g)

Ground truth in this repo today: **`scipy` present; `cvxpy` / `quadprog` / `cvxopt` absent**
(probed 2026-07-19). Three items need constrained convex optimization. Decision matrix:

| Option | Fits | Cost |
| --- | --- | --- |
| **A. scipy-only** (`scipy.optimize.minimize` SLSQP for QP; `linprog` HiGHS for LP) | small books (≤ few hundred names) | no new dep; slower/less robust at scale; hand-rolled constraints |
| **B. add `cvxpy` as optional `[opt]` extra** (lazy-import, like `[nautilus]`/`[trends]`) | any size; declarative constraints; DCP-verified convex | one optional dep; ECOS/OSQP backend |

**Recommendation:** **B** — add `cvxpy>=1.5` to a new `[opt]` extra, lazy-imported inside the
solver functions (hermetic tests skip when absent, mirroring `[nautilus]` gating in
`tests/experiment/test_promotion.py`). Rationale: turnover (`qs-l5z`), factor-budget box
(`qs-2xm`) and mean-CVaR LP (`qs-s9g`) are all textbook DCP problems; hand-rolling them in SLSQP
invites subtle infeasibility bugs the gates won't catch. Keep a **scipy fallback path** for the
mean-CVaR LP only (`linprog` is exact and dependency-free for that shape). **This dependency
decision MUST be recorded in `docs/changelog.md`** (every ticket's AC repeats this) with the
`[opt]` extra rationale and the CI-skip contract.

### 0.2 Non-negotiables inherited by every item

- **Tests-as-spec, hermetic**: each new primitive gets a `tests/**/test_*.py` written first,
  zero network, synthetic inputs — mirror a peer (`tests/portfolio/*`, `tests/experiment/*`).
- **PIT / causality**: any date-indexed panel (loadings, microstructure metrics) is emitted
  strictly ≤ `t-1`; the truncation gate must still pass.
- **Degeneracy check**: every generalization must **reduce to the delivered special case** under
  the old assumptions (scalar GP, full-neutralize, no-turnover POCS) — this is the cheapest
  correctness anchor and is a hard AC, not a nicety.
- **Reproduce a published number**: where a paper/textbook gives a worked example, the e2e must
  reproduce it within tolerance. "It runs and looks plausible" is not acceptance.
- **Close-out**: scoped `pytest` + `ruff` + `mypy src` green; capability page + `docs/changelog`
  updated; ledger entry where a research number is produced.

---

## 1. `qs-tnc` — Gârleanu-Pedersen multi-asset matrix aim (Riccati)

**Gap.** `src/quant/portfolio/dynamic_trading.py` ships the **scalar** GP:
`gp_trade_rate(gamma, lam, rho) -> float`, `gp_aim_scale(phi, gamma, lam, rho)`,
`gp_position_path(...)`. Missing: the **multi-asset matrix** solution — a trade-rate *matrix*
`M` and an aim built from a *matrix* mean-reversion `Φ`, so N assets with M predictors of
different decay speeds are traded jointly.

**Sources (evidence-grade).** Gârleanu & Pedersen, *Dynamic Trading with Predictable Returns and
Transaction Costs*, Journal of Finance 68(6), 2013 (NBER w15205 revision PDF carries the explicit
matrices). Core results used here: value function is **quadratic**, optimal policy **affine**;
the optimal portfolio is `x_t = (I − M) x_{t−1} + M · aim_t`; the trade-rate matrix `M` comes from
the **stabilizing solution of a matrix Riccati equation** whose coefficients are the transaction-
cost matrix `Λ`, the risk term `γΣ`, and the factor-dynamics matrix `Φ`; the **aim** is a
weighted sum of the current and expected-future Markowitz portfolios, with slower-decay
predictors up-weighted.

**Design.**
- File: extend `src/quant/portfolio/dynamic_trading.py` (no parallel module).
- New signatures (design only):
  - `gp_trade_matrix(Gamma: np.ndarray, Sigma: np.ndarray, Lambda: np.ndarray, rho: float) -> np.ndarray`
    — returns `M` (N×N). Algorithm: form the discrete-time LQ problem GP reduce to; obtain the
    stabilizing Riccati solution `A_xx` via `scipy.linalg.solve_discrete_are` (dependency-free);
    derive `M = (Λ + A_xx)^{-1} A_xx` (matrix analogue of the scalar `a/λ`).
  - `gp_aim_matrix(B: np.ndarray, Phi: np.ndarray, Sigma: np.ndarray, gamma: float, M: np.ndarray) -> np.ndarray`
    — the aim operator mapping current factor loadings/forecasts to the aim portfolio via the
    geometric matrix sum `Σ_{τ≥0} [(I−M)(I−Φ)]^{τ} …` (closed form; slower Φ → larger weight).
  - `gp_position_path_matrix(aims: np.ndarray, M: np.ndarray, x0: np.ndarray) -> np.ndarray`
    — apply `x_t = (I−M) x_{t−1} + M aim_t` across the path.
- Keep scalar functions untouched; the matrix versions call into the same `_gp_*` helpers where
  the scalar reduction holds.

**Strict acceptance.**
1. **Paper example reproduced**: on GP-2013's own two-security / two-predictor calibration, the
   computed `M`, `aim`, and steady-state position match the paper's reported values to ≤1e-6
   (numbers transcribed into the test as literals).
2. **Degeneracy**: with `Gamma=λI`, `Sigma=σ²I`, `Phi=φI` (scalar-equivalent), `gp_trade_matrix`
   diagonal entries equal `gp_trade_rate(gamma, λ, rho)` and `gp_aim_matrix` reduces to
   `gp_aim_scale(...)·Markowitz` — asserted elementwise ≤1e-9.
3. **Riccati validity**: `A_xx` is symmetric PSD and satisfies the DARE residual ≤1e-8;
   `spectral_radius(I−M) < 1` (the path is stabilizing / non-explosive).
4. `ruff` + `mypy src` green; no new runtime dep (uses `scipy.linalg`).

**E2E test** (`tests/portfolio/test_gp_matrix.py`, hermetic):
- Feed the GP-2013 calibration → assert (1)+(3).
- Feed a scalar-equivalent triple → assert (2).
- Feed a random stable `Φ` (‖eig‖<1) + PD `Σ`,`Λ` → assert the position path converges to the
  static Markowitz aim as `Λ→0` (frictionless limit: `M→I`).

---

## 2. `qs-l5z` — turnover-constrained mean-variance (QP)

**Gap.** `src/quant/risk/optimize.py::optimize_portfolio` (POCS) covers factor-neutral +
dollar-neutral + gross + per-name cap, but **not a general turnover constraint**
`Σ|wᵢ − w0ᵢ| ≤ τ_max`.

**Sources.** Standard convex reformulation (DileQuante; Tidy-Finance; *Portfolio Optimization*
book §7): split the trade into non-negative buy/sell legs `w − w0 = b − s`, `b,s ≥ 0`, and bound
`Σ(bᵢ + sᵢ) ≤ τ_max` — a linear constraint, so the problem stays a convex QP
`min ½γ wᵀΣw − μᵀw` s.t. budget / neutrality / box / turnover.

**Design.**
- File: new `constrained_mean_variance(...)` in `src/quant/risk/optimize.py` (peer of
  `optimize_portfolio`), backed by the `[opt]` cvxpy solver (§0.1).
- Signature (design only):
  `constrained_mean_variance(alpha, model, *, w_prev, max_turnover=None, dollar_neutral=True, gross=1.0, max_position=None, factor_neutral=False) -> pd.Series`.
- Algorithm: build cvxpy problem with variables `w, b, s`; constraints `w−w_prev==b−s`,
  `b,s>=0`, `sum(b+s) <= max_turnover`, plus the existing neutrality/gross/box; objective the
  MV utility. `max_turnover=None` ⇒ constraint dropped (must match POCS).

**Strict acceptance.**
1. **Reduction**: `max_turnover=None` (and matching flags) reproduces `optimize_portfolio(...)`'s
   POCS solution to ≤1e-6 on a shared synthetic `(alpha, Σ)` — the two code paths must agree
   where they overlap.
2. **Constraint binding**: with a tight `max_turnover`, the realized turnover `Σ|w−w_prev|`
   equals `τ_max` to ≤1e-6 (constraint active) and utility is ≤ the unconstrained utility.
3. **Feasibility/optimality**: KKT residual small; solution respects every declared constraint.
4. Dependency decision (`[opt]`/cvxpy) written to `docs/changelog`; hermetic test **skips** when
   cvxpy absent (CI contract), mirroring `[nautilus]`.

**E2E test** (`tests/risk/test_constrained_mv.py`, hermetic, `skip if no cvxpy`):
- 5-asset toy with known `Σ`,`μ`,`w_prev`: assert (1) against POCS and (2) turnover binds.
- Sweep `τ_max` from 0 → ∞: assert monotone — turnover↑ ⇒ utility↑, converging to the
  unconstrained optimum (the turnover/return frontier is non-decreasing).

---

## 3. `qs-2xm` — factor-exposure budget cap (not full neutralization)

**Gap.** `src/quant/portfolio/factor_risk.py` and `src/quant/risk/neutralize.py::factor_neutralize`
enforce **full** neutrality `Bᵀw = 0`. Missing: a **budget box** `|Bᵀw| ≤ c` (per factor) — keep
a bounded, intentional exposure rather than zeroing it (Barra/Grinold-Kahn active-risk control).

**Sources.** Grinold & Kahn, *Active Portfolio Management* (factor-exposure constraints);
MathWorks "Portfolio Optimization with Target Factor Exposures" (`Beta' * w` bounded/targeted);
MSCI Barra active-risk notes. The constraint `−c ≤ Bᵀw ≤ c` is linear ⇒ convex.

**Design.**
- File: `src/quant/portfolio/factor_risk.py` — add `factor_budget_cap(weights, loadings, budget)`
  returning a `ConstructFn` (same shape as the existing `factor_neutralize` construct hook), and
  wire an optional `factor_budget: Mapping[str, float] | None` into `optimize_portfolio` /
  `constrained_mean_variance` as a box on `Bᵀw`.
- Two implementations, pick per size: (a) **projection** onto the box `{w : |Bᵀw| ≤ c}` inside
  the POCS loop (dependency-free, composes with the existing `iters`); (b) **cvxpy** box
  constraint when the `[opt]` path is already active. Spec recommends (a) for the construct hook
  (keeps the overlay dependency-free) and (b) inside the QP.

**Strict acceptance.**
1. **Budget respected**: post-construction `|Bᵀw| ≤ budget` elementwise (≤1e-8 tolerance) on
   random loadings.
2. **Reduction**: `budget=0` reproduces `factor_neutralize` (`Bᵀw=0`) to ≤1e-9.
3. **Minimal distortion**: the projected `w` is the closest point (L2) to the input book that
   satisfies the box — assert against a brute-force QP on a small case.
4. **Causal**: loadings are PIT (visible ≤ t−1); truncation gate passes. `ruff`/`mypy` green.

**E2E test** (`tests/portfolio/test_factor_budget.py`, hermetic):
- Book with a deliberate +2σ momentum tilt + 3-factor loadings: cap at `budget=0.5` → assert (1),
  (3); set `budget=0` → assert (2) equals `factor_neutralize`.
- Compose the construct hook onto a committed momentum book through the overlay path and assert
  the realized factor exposure series stays inside the band every date (no lookahead).

---

## 4. `qs-2al` — cross-config CPCV → PBO

**Gap.** `src/quant/experiment/splits.py::reconstruct_cpcv_paths` gives the CPCV path
distribution for a **single** strategy; `overfitting.py::probability_of_backtest_overfitting`
gives **CSCV**-based PBO for a sweep. Missing: **PBO computed over the combinatorial CPCV path
matrix across many configs** (the CPCV-native PBO, stronger than CSCV block-halving).

**Sources.** López de Prado, *Advances in Financial ML* (ch. 12, CPCV); Bailey & López de Prado,
*The Probability of Backtest Overfitting* (CSCV logic reused). Path-count identity confirmed:
with `N` groups and `k` test groups, **number of paths `φ = C(N,k)·k / N`** (e.g. N=6,k=2 ⇒ 5
paths). Purge + embargo remove leakage/serial-correlation between train and test.

**Design.**
- File: `src/quant/experiment/overfitting.py` (or `search.py`) — add
  `cpcv_pbo(perf_by_config_by_group, *, n_groups, k_test, embargo) -> dict` reusing the CSCV
  rank→logit machinery on CPCV splits instead of block halves.
- Algorithm: for each of the `C(N,k)` test-group combinations, aggregate each config's IS score
  on the complementary train groups and OOS score on the `k` test groups (respecting purge +
  embargo already in `splits.py`); pick the IS-best config; record its OOS rank; `PBO = P(OOS
  rank in bottom half)` via the logit of relative ranks (identical estimator to the CSCV path,
  fed by CPCV paths).

**Strict acceptance.**
1. **Path count**: the number of generated paths equals `C(N,k)·k/N` exactly (asserted for
   several `(N,k)`), and each config's reconstructed path length equals the number of groups.
2. **Consistency with the sweep PBO**: on a shared synthetic performance matrix, `cpcv_pbo` and
   the existing `sweep_and_pbo` (CSCV) agree within Monte-Carlo tolerance (both ≈0.5 on pure
   noise; both →0 on a genuinely dominant config) — the two estimators must not disagree in
   sign of conclusion.
3. **Leakage guard**: injecting a config that peeks across the purge boundary is detected (its
   PBO drops implausibly) — a red-team fixture asserts purge/embargo actually bite.
4. Hermetic; `ruff`/`mypy` green; ledger/docs note.

**E2E test** (`tests/experiment/test_cpcv_pbo.py`, hermetic, seeded):
- Pure-noise config matrix (no real edge) → PBO ≈ 0.5 ± tol, and equals CSCV within tol.
- One config with a real constant edge added → PBO → 0.
- Assert the path-count identity for `(N,k) ∈ {(6,2),(8,2),(10,3)}`.

---

## 5. `qs-s9g` — robust / resampled portfolios (Michaud + mean-CVaR)

**Gap.** No estimation-uncertainty-aware construction. Two independent, well-posed additions;
**shipping either one satisfies the ticket** (the other becomes a follow-up).

**Sources.** Michaud (1998), *Efficient Asset Management* — the **Resampled Efficient Frontier**:
Monte-Carlo resample `(μ,Σ)` from their sampling distribution, solve the MV frontier per draw,
average portfolios by rank → smoother, all-asset weights. Rockafellar & Uryasev (2000/2001),
*Optimization of Conditional Value-at-Risk* — **mean-CVaR as an LP**: minimize
`ζ + 1/((1−α)S) Σ_s z_s` over `(w, ζ, z)` with `z_s ≥ −r_sᵀw − ζ`, `z_s ≥ 0`, plus
return/budget/box — a linear program (scipy `linprog` HiGHS solves it exactly, **no cvxpy
needed**).

**Design.**
- File: new `src/quant/risk/robust.py`.
- `resampled_frontier(mu, Sigma, *, n_draws=500, n_points=20, seed) -> pd.DataFrame`
  — loop: draw `(μ_i,Σ_i)` ~ sampling dist (Wishart for Σ, MVN for μ given sample size `T`),
  solve the existing MV frontier, collect; average weights across draws at each rank; return the
  resampled frontier. Randomness must be `seed`-driven (no bare `Math.random`/`np.random` without
  seed — reproducibility gate).
- `mean_cvar_portfolio(scenarios, *, alpha=0.95, target_return=None) -> pd.Series`
  — build the RU LP and solve with `scipy.optimize.linprog` (method="highs"). Dependency-free.

**Strict acceptance.**
1. **Textbook reproduction (at least one path)**: `mean_cvar_portfolio` on a small fixed scenario
   set reproduces the RU worked example / a hand-computed 2-asset CVaR optimum to ≤1e-6; **or**
   `resampled_frontier` reproduces the Michaud property (all-asset, smoother weights: the
   resampled min-var weight vector has strictly smaller L∞ and more non-zeros than the plug-in
   min-var on an ill-conditioned `Σ`) with a seeded, asserted numeric.
2. **CVaR identity**: at the optimum, `ζ` equals the empirical VaR_α and the objective equals the
   empirical CVaR_α of `−r_sᵀw` (definitional check).
3. **Determinism**: same seed ⇒ bitwise-identical resampled frontier (reproducibility).
4. Dependency decision documented (mean-CVaR = scipy-only; Michaud = scipy-only); hermetic tests.

**E2E test** (`tests/risk/test_robust.py`, hermetic, seeded):
- Fixed 3-asset scenario matrix → assert (2) CVaR identity and (1) against the hand value.
- Ill-conditioned `Σ` (near-collinear pair) → assert resampled min-var is more diversified than
  plug-in (Michaud property), seeded and reproducible (3).

---

## 6. `qs-lcp` — microstructure extended metrics (Roll / Kyle λ / VPIN)

**Gap.** Only **Amihud** (`data/liquidity.py::amihud_illiquidity`, `alpha/cross_section.py::
illiquidity_score`) is delivered. Missing: a second-generation spread/impact estimator. Ticket
AC: **at least one** new indicator with reader + hermetic test, no lookahead, capability page
registered.

**Sources.** Roll (1984): `Ŝ = 2√(−Cov(Δp_t, Δp_{t−1}))` when the serial covariance is negative,
else 0 — needs only a trade-price series. Kyle (1985): `Δp = λ·Q` ⇒ λ = price impact per unit
**signed** order flow (regression of price change on net signed volume). Easley-López de
Prado-O'Hara (2012) **VPIN**: volume-clock buckets of equal volume `V`, bulk-classify buy/sell
volume per bucket (standardized price change through the normal CDF), `VPIN = Σ|V_buy − V_sell| /
(n·V)`.

**Design & sequencing (by data cost).**
- **Roll first (tractable now, from bars)** — new `roll_spread(prices, *, window)` in
  `src/quant/data/liquidity.py` (peer of `amihud_illiquidity`): rolling `2√(max(0, −Cov(Δp,Δp₋₁)))`.
  Pure function over the close series the repo already has. This alone satisfies the ticket.
- **Kyle λ (data-gated)** — `kyle_lambda(price_change, signed_volume, *, window)`: rolling OLS
  slope. Needs **signed/net order flow** → intraday or a bulk-classification step; mark as
  data-gated (requires the intraday tier), not backfillable from EOD.
- **VPIN (data-gated, hardest)** — `vpin(trades, *, bucket_volume, n_buckets)`: volume-clock
  bucketing + bulk volume classification. Needs tick/one-minute signed volume; data-gated.
- All emit **PIT** series (metric at `t` uses data ≤ `t`; the cross-sectional consumer lags one
  bar, like `illiquidity_score`). Register in `docs/reference/capabilities.md`.

**Strict acceptance.**
1. **Roll reproduction**: on a synthetic bid-ask bounce series with a *known* implied spread `s`
   (prices = efficient price ± s/2 with i.i.d. side flips), `roll_spread` recovers `s` within
   Monte-Carlo tolerance; where serial covariance is positive, returns 0 (definition honored).
2. **Kyle λ reproduction** (if built): on synthetic `Δp = λ₀Q + ε`, recovers `λ₀` within CI.
3. **VPIN sanity** (if built): a toxic (one-sided) synthetic flow gives VPIN → 1; balanced flow →
   0; buckets hold equal volume by construction.
4. **No lookahead**: metric at `t` never uses `t+…`; truncation/PIT test passes. Reader has a
   hermetic test; capability page updated.

**E2E test** (`tests/data/test_microstructure.py`, hermetic):
- Roll: generate the bounce series with `s=0.02`, assert recovery (1) and the positive-cov→0
  branch.
- (If Kyle/VPIN in scope) seeded synthetic flow → assert (2)/(3).
- Feed the metric into a cross-sectional overlay and assert the one-bar lag (no same-bar leak).

---

## 7. Sequencing & dependency graph

```
qs-lcp (Roll)      ─ tractable now, no dep, no solver ── do first (fast win)
qs-2al (CPCV-PBO)  ─ reuses existing CSCV/CPCV machinery, no new dep ── do second
qs-s9g (mean-CVaR) ─ scipy linprog only ─┐
qs-l5z (turnover)  ─ needs [opt]/cvxpy  ─┼─ gated on §0.1 dependency decision
qs-2xm (factor cap)─ POCS projection (dep-free) or [opt] ─┘  (do 2xm's projection path first)
qs-tnc (GP matrix) ─ scipy.linalg only, but math-heaviest ── do last / independent
```

- **No new dependency** items (`qs-lcp` Roll, `qs-2al`, `qs-tnc`, `qs-2xm` projection path,
  `qs-s9g` mean-CVaR) can proceed immediately.
- The `[opt]`/cvxpy decision (§0.1) blocks only `qs-l5z` and the QP path of `qs-2xm`/Michaud —
  make that call, record it in `docs/changelog`, then unblock.
- Each item is one ticket → one worktree → one PR; file domains are disjoint
  (`portfolio/dynamic_trading.py`, `risk/optimize.py`, `portfolio/factor_risk.py`,
  `experiment/overfitting.py`, `risk/robust.py`, `data/liquidity.py`) so they **can run in
  parallel** per the repo's parallel-only-if-disjoint rule — except `qs-l5z` and `qs-2xm` both
  touch `risk/optimize.py`, so serialize those two.

## 8. Definition of done (whole architecture-TODO round)

1. §0.1 solver decision made and in `docs/changelog`.
2. Each of the six either merged with its strict AC met **or** explicitly deferred with the
   data-gate reason on record (Kyle/VPIN may defer behind the intraday tier; the second Michaud/
   CVaR path may defer) — no item left "looks done" without its reproduction test.
3. Every merged primitive: hermetic test reproduces a published/hand number, degenerates to the
   prior special case, PIT-clean; scoped `pytest` + `ruff` + `mypy src` green; capability page +
   changelog updated.

## Sources

- Gârleanu & Pedersen (2013), *Dynamic Trading with Predictable Returns and Transaction Costs*,
  JF 68(6) — [NBER w15205](https://www.nber.org/papers/w15205).
- López de Prado (2018), *Advances in Financial ML*, ch. 12 (CPCV); Bailey & López de Prado,
  *The Probability of Backtest Overfitting* — [ResearchGate](https://www.researchgate.net/publication/318600389_The_probability_of_backtest_overfitting).
- Turnover-constrained MV QP — [DileQuante](https://dilequante.com/portfolio-optimization-minimize-risk-with-turnover-constraint-via-quadratic-programming/) · [Tidy Finance (Python)](https://www.tidy-finance.org/python/constrained-optimization-and-backtesting.html).
- Grinold & Kahn, *Active Portfolio Management*; factor-exposure targets — [MathWorks](https://blogs.mathworks.com/finance/2026/05/14/portfolio-optimization-with-target-factor-exposures/).
- Michaud (1998), *Efficient Asset Management* — [Resampled Efficient Frontier (Wikipedia)](https://en.wikipedia.org/wiki/Resampled_efficient_frontier); Rockafellar & Uryasev (2000), *Optimization of CVaR* — [PyPortfolioOpt CVaR docs](https://pyportfolioopt.readthedocs.io/en/latest/GeneralEfficientFrontier.html).
- VPIN: Easley, López de Prado, O'Hara (2012) — [quantresearch.org PDF](https://www.quantresearch.org/Brock_Jiang_Jinzhi_2015.pdf); Roll (1984) estimator — [Ødegaard lecture notes](https://www.ba-odegaard.no/teach/notes/liquidity_estimators/roll_spread_estimator/roll_lectures.pdf); Kyle (1985) λ.
