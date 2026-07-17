# The pod book — central risk + capital allocation

!!! note "落地状态(与当前分支代码核对)"
    **本页描述的一切均已落地。** `PodRiskLimits` / `AllocationResult` / `pod_stopout` / `gross_exposure` / `net_exposure` / `cap_gross` / `rolling_sharpe_weights` / `correlation_penalty` / `allocate` 全在 [`quant.portfolio.allocation`](#api-and-class-reference);`gate_book` / `book_diversification_gate` / `BookResult`(含 `.detail` 的 `var_95`/`es_95`)在 `quant.experiment.book`;`reconcile` / `ReconcileResult` 在 `quant.experiment.reconcile`;`rolling_beta` / `beta_hedge` / `factor_exposures` 在 `quant.portfolio.factor_risk`(`cap_weights` 的实现在 `quant.portfolio.construction`,`allocate` 复用它)。
    **唯一仍是路线图的**是"连续上新 pod 顶替被 kill 的"闭环(`relock` 只是单槽复活的近似,见页末),以及 `reconcile → ledger` 的自动告警(需 live/paper feed)。

> The layer that turns a pile of independent alpha **pods** (return streams) into a
> Citadel-style **book**. It is *superordinate* to any single pod: it runs two tiers
> of risk control at once and decides how much capital each pod gets — while staying
> strictly causal so the whole book can be re-gated by `run_experiment`. Module:
> [`quant.portfolio.allocation`](#api-and-class-reference). Rationale & sourcing:
> [Citadel-style framework PRD](citadel-framework-prd.md).

## Why this layer exists

A single Sharpe-0.6 sleeve is unremarkable. The platform's edge is the *machine* that
combines many low-correlation pods, budgets their risk centrally, and pulls capital from
losers fast. Across every elite multi-manager fund the organizing principle is the same:

> *"The firm provides infrastructure, capital, and risk oversight. The pod provides the
> alpha. Everything flows from that division."*

This repo already had the alpha seams (`Factor`/`Strategy`), the statistical kill-switch
(`run_experiment` gates), and risk *primitives* (`vol_target`, `drawdown_guard`,
`risk_parity`, `combine_sleeves`). What was missing is the **central two-tier risk +
dynamic capital-allocation engine** that composes them into a book. That is this module.

## Design graph — the two-tier pipeline

```mermaid
flowchart LR
  subgraph Pods["Pods — independent alpha units"]
    P1["pod A returns"]
    P2["pod B returns"]
    P3["pod … returns"]
  end

  subgraph Tier1["Tier 1 · per-pod risk"]
    SO["pod_stopout<br/>5% → de-risk (½)<br/>7.5% → kill (latched)"]
  end

  subgraph Capital["Dynamic capital"]
    RW["rolling_sharpe_weights<br/>capital → high-Sharpe pods"]
  end

  subgraph Tier2["Tier 2 · firm risk"]
    CG["cap_gross<br/>de-lever to max_gross"]
  end

  P1 & P2 & P3 --> SO
  P1 & P2 & P3 --> RW
  SO --> MUL(("× "))
  RW --> MUL
  MUL --> CG --> BOOK["firm_return<br/>+ per-pod weights<br/>(AllocationResult)"]
  BOOK --> GATE["run_experiment<br/>purged-CV · DSR · PBO"]
```

Two tiers run **simultaneously**, exactly like a central risk desk: a pod can be inside
its own limits yet still trimmed by the firm-aggregate gross cap. The output is a plain
return/weight panel, so a leaky allocator fails the truncation gate just like a leaky
signal does — the book is held to the same honesty bar as any idea.

## How `allocate()` flows

```mermaid
sequenceDiagram
  participant U as caller
  participant A as allocate()
  participant S as pod_stopout (per pod)
  participant W as rolling_sharpe_weights
  participant C as cap_gross
  U->>A: pod_returns, window, limits, max_gross
  A->>A: align returns into a panel (inner-join on dates)
  A->>S: drawdown stop-out per pod (causal, latched kill)
  A->>W: trailing-Sharpe capital weights (causal, lag-1)
  A->>A: effective = base_weights × stopout
  A->>C: firm gross cap (de-lever only)
  A->>U: AllocationResult(firm_return, weights, stopout)
```

### The one invariant: causality

Every decision on day *t* uses information only through *t−1* (mirrors `vol_target` /
`drawdown_guard`): trailing-Sharpe weights and the drawdown stop-out are both lagged one
day. A return printed on day *t* can never move day *t*'s own capital or risk. This is
enforced by an explicit "future bar cannot move today's decision" test for each function
(`tests/portfolio/test_allocation.py`).

## API and class reference

### `PodRiskLimits` (frozen dataclass)

The per-pod risk budget. Defaults follow the documented Millennium stop-out pattern.

| field | type | default | meaning |
|---|---|---|---|
| `derisk_drawdown` | `float` | `0.05` | drawdown past this → capital cut to `derisk_scale` (recoverable) |
| `kill_drawdown` | `float` | `0.075` | drawdown past this → pod terminated |
| `derisk_scale` | `float` | `0.5` | capital multiplier while in the de-risk band |
| `relock` | `int` | `0` | kill cooldown in bars: `0` = permanent latch; `>0` = the slot reopens after the cooldown with a reset high-water mark (a fresh replacement pod) |

Validates `0 < derisk_drawdown < kill_drawdown`, `derisk_scale ∈ [0, 1)`, and `relock ≥ 0`.

### `AllocationResult` (dataclass)

| field | type | meaning |
|---|---|---|
| `firm_return` | `pd.Series` | aggregate book return stream — a valid `run_experiment` input |
| `weights` | `pd.DataFrame` | per-pod *effective* capital actually held (post stop-out & gross cap) |
| `stopout` | `pd.DataFrame` | per-pod risk multiplier, for audit |

`gate_book`'s `BookResult.detail` also carries the book-level **tail risk** a central risk
desk reads alongside the verdict: `var_95` (5% Value-at-Risk) and `es_95` (Expected Shortfall),
via [`quant.portfolio.risk_metrics`](citadel-framework-prd.md) (`value_at_risk` / `expected_shortfall`).

### Functions

| signature | returns | contract |
|---|---|---|
| `pod_stopout(returns, limits=PodRiskLimits())` | `pd.Series` | causal exposure multiplier: `1.0` / `derisk_scale` / `0.0`. The kill is **latched** (permanent for the rest of the sample); the de-risk band is recoverable. |
| `gross_exposure(weights)` | `pd.Series` | per-date gross (L1, `Σ|w|`) — the leverage |
| `net_exposure(weights)` | `pd.Series` | per-date net (`Σw`) — the directional tilt |
| `cap_gross(weights, *, max_gross=1.0)` | `pd.DataFrame` | scales each date's book **down** so gross ≤ `max_gross`; a book already inside the cap is untouched (never levers up) |
| `rolling_sharpe_weights(returns, *, window, periods_per_year=252)` | `pd.DataFrame` | causal, lag-1 capital weights ∝ trailing Sharpe (≤0 Sharpe → 0 capital); each row's positive weights sum to 1, or 0 if all pods are non-positive |
| `correlation_penalty(returns, *, window)` | `pd.DataFrame` | causal, lag-1 per-pod multiplier in `[0, 1]` = `1 − mean‖corr‖` with the other pods; an independent pod keeps full weight, a redundant one is pushed toward 0 (*de-correlation is the product*) |
| `cap_weights(weights, *, bound)` | `pd.Series` | enforce a per-name weight cap, redistributing the excess equally and preserving the total (Kakushadze's bound-each-alpha step / a single-pod concentration limit); infeasible bound → equal weights |
| `allocate(pod_returns, *, window, limits=PodRiskLimits(), max_gross=1.0, periods_per_year=252, decorrelate=False, max_weight=None)` | `AllocationResult` | the full pipeline: stop-out → Sharpe weights (× correlation penalty if `decorrelate=True`, capped per-pod at `max_weight` if set) → gross cap → book return. `pod_returns` is a `{name: series}` mapping or an aligned DataFrame. |

## Gating the book — the statistical kill, one level up

A book is held to the same honesty bar as any single signal. `gate_book`
([`quant.experiment.book`](citadel-framework-prd.md)) allocates the pods, then runs the
combined firm return through a **deflated-Sharpe** gate (is the blended edge real after
the multiple testing that produced it) plus a **real-diversification** check (does
combining the sleeves actually beat the best single one). A flattering blend can't slip
through just because its parts looked good apart.

```mermaid
flowchart LR
  PODS["pod returns"] --> ALLOC["allocate()"]
  ALLOC --> FIRM["firm_return"]
  FIRM --> DSR["deflated_sharpe_gate<br/>(n_trials)"]
  PODS --> DIV["book_diversification_gate<br/>(div_ratio > 1?)"]
  DSR --> V{"any FAIL?"}
  DIV --> V
  V -->|no| PASS["BookResult: PASS"]
  V -->|yes| REJ["BookResult: REJECT"]
```

| signature | returns | contract |
|---|---|---|
| `book_diversification_gate(pod_returns, *, periods_per_year=252)` | `GateResult` | WARN when `div_ratio ≤ 1` (combining doesn't beat the best single sleeve — diversification illusory); else OK |
| `gate_book(pod_returns, *, n_trials, window, limits=PodRiskLimits(), max_gross=1.0, periods_per_year=252, decorrelate=False, max_weight=None, family="book", ledger_root=None)` | `BookResult` | allocate (forwarding `decorrelate`/`max_weight`/`max_gross`) → deflated-Sharpe gate on the firm return + diversification gate → `PASS`/`REJECT`, carrying the full `AllocationResult` audit trail (plus `var_95`/`es_95` tail risk in `.detail`); with `ledger_root` the verdict is recorded to the honest research ledger (shows up in `scoreboard`) |

### After deployment — sim-vs-live reconciliation

The gates answer *is the edge real* and *does it survive realistic execution*. Once a book
is live, `reconcile` ([`quant.experiment.reconcile`](citadel-framework-prd.md)) closes the
loop: it compares the realized stream against the paper stream it was promoted on and
surfaces unmodeled cost (a negative **mean drift**), edge erosion (negative **Sharpe
decay**), and execution noise (rising **tracking error**) — the alpha-decay monitor.

| signature | returns | contract |
|---|---|---|
| `reconcile(live_returns, paper_returns, *, periods_per_year=252)` | `ReconcileResult` | aligns the streams and reports `correlation`, `tracking_error`, `mean_drift`, `paper_sharpe`/`live_sharpe`, `sharpe_decay`, `hit_rate` (pure function — no live feed needed) |

## Factor neutralization — keep the idiosyncratic

Citadel's construction goal is to *maximize idiosyncratic risk and neutralize broad
factor exposure* (market beta, size, momentum), beta-hedged via an index/futures overlay.
[`quant.portfolio.factor_risk`](citadel-framework-prd.md) does the return-stream version:
estimate a stream's trailing beta to a factor and subtract the factor-mimicking component,
leaving the residual (idiosyncratic) return. Both are causal (the beta is lagged one day).

| signature | returns | contract |
|---|---|---|
| `rolling_beta(returns, factor, *, window)` | `pd.Series` | causal, lag-1 trailing beta `Cov/Var` of the stream on the factor; NaN when the factor has no variance in the window |
| `beta_hedge(returns, factor, *, window)` | `pd.Series` | the neutralized residual `returns − beta_{t−1}·factor_t` — net factor exposure ≈ 0, isolating the idiosyncratic return |
| `factor_exposures(returns, factors)` | `FactorExposure` | multi-factor risk decomposition: OLS loadings (betas) on a factor panel + `alpha`, systematic fraction `r_squared`, and `idio_vol` vs `total_vol` — the central-risk view (maximize idiosyncratic, minimize factor risk) |

```python
from quant.portfolio.factor_risk import beta_hedge
# market-neutralize the book against a market factor (e.g. SPY returns)
neutral_book = beta_hedge(book.firm_return, spy_returns, window=252)
```

## Worked example

```python
from quant.portfolio.allocation import PodRiskLimits, allocate

# three independent, market-neutral sleeves (FX value, PEAD, low-vol), each a return Series
book = allocate(
    {"fx_value": fx_value_ret, "pead": pead_ret, "low_vol": low_vol_ret},
    window=252,                                   # trailing window for capital weights
    limits=PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075),
    max_gross=1.0,                                # firm gross cap (1.0 = fully invested, no leverage)
)

book.firm_return       # the book's daily return stream
book.weights           # per-pod capital actually held each day (the audit trail)
book.stopout           # per-pod risk multiplier (1.0 / 0.5 / 0.0)

# the book is just another return stream → re-gate it like any signal
from quant.backtest.metrics import compute_metrics
print(compute_metrics((1 + book.firm_return.dropna()).cumprod()).summary())
```

## Pod replacement (the `relock` lifecycle)

By default the kill is a **permanent latch** (`relock=0`), matching the documented "pod
terminated" behaviour — but over a long sample a book of volatile pods then steadily loses
members. The real platform continuously onboards fresh pods to replace killed ones, so
`PodRiskLimits(relock=N)` models that: a kill locks the slot flat for `N` bars, then reopens
it with the high-water mark reset — a fresh replacement pod taking over the slot. This keeps
a long-running book invested instead of bleeding to zero (`tests/portfolio/test_allocation_relock.py`
asserts the book stays deployed at the tail with `relock` on). `relock=0` keeps the fast
vectorized permanent-latch path byte-for-byte unchanged.

## See also

- [Citadel-style framework PRD](citadel-framework-prd.md) — the blueprint, gap analysis, and roadmap
- [设计哲学与 seam 地图](index.md) — the four extension points this layer sits above
- [当前架构与数据流](data-flow.md) — where the book plugs into the gates
