# qs-z5bn · Block-bootstrap confidence intervals for Sharpe / DSR

**Status: isolated spike + a real library evaluation. No verdict, no ledger row, no
`n_trials` charged.** No Sharpe of any real strategy appears anywhere in this spike; every
number in the tests is drawn from a distribution we wrote down ourselves.

## The claim (not tested here)

`quant.experiment.gates` prices multiple testing with **closed-form** deflated /
probabilistic Sharpe. A closed form gives a point verdict, not an interval, and it leans on
iid-ish returns — an assumption that overlapping positions, slow-turnover books and
vol-targeting all break. A distribution-free block bootstrap widens by itself under
dependence and hands the reader an interval. The ticket's own grep held up: there is **no
bootstrap-type interval tool anywhere in `quant.experiment` / `quant.backtest`** today
(`quant/risk/robust.py` only *mentions* bootstrap draws as a possible scenario source).

This is tooling, not alpha. Its value is that it makes existing verdicts more honest, not
that it finds an edge.

## Library evaluation — the part the ticket actually asked for

`tsbootstrap` **is installable in this offline-ish container** (verified today through the
agent proxy):

```
uv pip install --dry-run tsbootstrap
  Resolved 10 packages ... Would install 3: narwhals, scikit-base, tsbootstrap==0.7.2
```

Three new packages, no `statsmodels`, no compiled toolchain. Probed via
`uv run --with tsbootstrap` (ephemeral overlay — the worktree `.venv` was **not** modified):

| Capability | `tsbootstrap` 0.7.2 | this spike |
| --- | --- | --- |
| moving / circular / non-overlapping / tapered / stationary block | yes | moving + stationary |
| **automatic block length** (Politis-White flat-top) | yes, `block_length="auto"` | no — cube-root heuristic only |
| interval kinds | percentile, basic, studentized, **BCa** | percentile, basic, BC |
| one-call API | `conf_int(x, statistic=..., method=MovingBlock(...), alpha=...)` | `bootstrap_statistic(...)` |
| speed | 999 replicates of a Sharpe on n=300 in **0.04 s** | comparable (vectorised index draw, Python loop over replicates) |
| extras | `diagnose()`, sieve/AR/ARIMA/VAR bootstraps, EnbPI/ACI conformal intervals | none |

**Recommendation:** take the dependency. The one piece that is genuinely hard to get right —
data-driven block length — is exactly the piece `tsbootstrap` ships and this spike does not.
Its conformal interval machinery (`EnbPI`, `ACI`, `NexCP`) is also directly relevant to
**qs-g6ri**, so one dependency serves two tickets.

**Then why does this module exist?** Two reasons that survive the recommendation:
1. It is the **oracle**. The tests below pin the resamplers against closed forms (Lo's iid
   standard error; the AR(1) long-run-variance factor). Whichever implementation the repo
   ends up calling has to reproduce those, and now there is a hermetic test that says so.
2. It is the **offline fallback**. CI here is self-hosted on fornax and the repo's rule is
   no network in tests; a ~90-line pure-numpy resampler that needs nothing is cheap
   insurance if the dependency is ever refused.

Adding `tsbootstrap` to `pyproject.toml` is a `src`/config change and is therefore **not**
made by this spike — it is a proposal, listed under "seam" below.

## Mechanism

`block_bootstrap.py`:

| Function | What it does |
| --- | --- |
| `moving_block_indices` | Künsch (1989) overlapping fixed-length blocks; `b = 1` is the iid bootstrap |
| `stationary_bootstrap_indices` | Politis-Romano (1994) geometric blocks, circular wrap |
| `heuristic_block_length` | `ceil(n^(1/3))` — rate-correct, constant-free, honestly labelled a heuristic |
| `sharpe_ratio` | `mean/std` with `sqrt(periods_per_year)`; **raises** on degenerate input instead of returning `inf`/`nan` |
| `sharpe_standard_error_lo` | Lo (2002) iid asymptotic SE — used as the oracle, not as a replacement |
| `bootstrap_statistic` | driver: any callable statistic, percentile / basic / BC intervals, `BootstrapResult` receipt |

## Implemented vs stubbed

* **Implemented:** everything above. `bootstrap_statistic` is statistic-agnostic, so a
  deflated-Sharpe callable can be dropped in unchanged.
* **Stubbed / absent:** Politis-White automatic block length (use `tsbootstrap`);
  studentized and BCa intervals; the two-sided *multiple-strategy* extension (Hansen's SPA /
  the stepwise bootstrap reality check), which is the natural sequel and a different ticket.
* **Not wired:** no `quant.*` import, nothing in `src/` imports this.

## What the tests actually prove

`tests/scout_labs/sharpe_block_bootstrap/test_block_bootstrap.py` — 20 tests, ~3s:

1. **Resampler definitions.** Index ranges; block-interior order preserved (steps of +1
   except at the exact number of joins); `b = 1` reaches every index uniformly; stationary
   run lengths have the requested geometric mean (20.0 asked, 19.7 measured) and the
   circular wrap actually happens.
2. **Two closed-form oracles.** With `b = 1` the bootstrap SE of the Sharpe reproduces
   `sqrt((1 + SR^2/2)/n)` to within 6%; the bootstrap SE of the *mean* reproduces
   `sd/sqrt(n)` to within 6%.
3. **Dependence is picked up.** On a synthetic AR(1) with `phi = 0.5` (a dependence
   structure we imposed), the block SE is strictly wider than the iid SE and lands within
   25% of the theoretical inflation factor `sqrt((1+phi)/(1-phi)) = 1.73`. Both schemes.
4. **Coverage.** 250 Monte Carlo replications of a series whose true Sharpe we chose:
   nominal 90% percentile interval covers it 86.4% of the time — pinned to the band
   `[0.82, 0.96]`, which is the honest statement that percentile intervals are only
   first-order accurate.
5. **Interval algebra.** `basic` is exactly the reflection `2*theta - percentile`; `bc` is
   ordered and stays near `percentile` when there is no bias to correct.
6. **Determinism and causality.** Same seed, same interval; different seed, different
   interval; appending future observations cannot change the estimate on a prefix.
7. **Degenerate inputs.** Flat series, NaNs, 2-D input, bad `alpha`, unknown scheme /
   interval kind, non-callable statistic all raise; a run where *every* resample is
   degenerate raises rather than returning an interval around a `nan`.

## What data would be needed to reach a verdict

Almost nothing new — that is this ticket's main virtue.

| Requirement | Detail |
| --- | --- |
| Input | the `oos_returns` series already present in `run_experiment`'s `detail` for every ledger row |
| Scope | ~100 existing ledger rows spanning PASS / REJECT / weak-lead, so the interval can be read against the verdict that was actually issued |
| Reachable? | the committed `research/ledger/*.parquet` snapshot is in-repo, but the per-row `oos_returns` are not — a rerun of the harness (or a vault read) is required, which needs the fornax raw zone |

## Pre-registered decision rule

This is a **tool**, so it is not judged by a Sharpe. It is judged by whether it changes any
verdict, and by whether it is calibrated.

* **Family:** none. A tool does not open a family and charges no `n_trials`. If it is ever
  used to *re-adjudicate* a rejected strategy, that re-adjudication runs under the
  original family and continues its cumulative `n_trials` (weak-lead protocol, rule 1).
* **Calibration (must hold before any use):** on synthetic series with a *known* Sharpe and
  a *known* dependence structure — AR(1) `phi` in `{0, 0.2, 0.5}`, `n` in `{250, 1000}` —
  the 90% interval must cover between 85% and 95% of the time over >= 1000 replications
  with the automatic block length. Fail this and the tool is not fit to be used at all.
* **Adoption criterion:** for the existing ledger rows, report the fraction whose 90%
  interval contains 0 while the row is recorded PASS. If that fraction is **zero**, the
  bootstrap adds no information over the closed forms and the honest outcome is "do not
  adopt" — a perfectly good REJECT for a tooling ticket. If it is non-zero, those rows are
  named and the interval is added to the gate output as a *report-only* field first.
* **Explicitly forbidden:** using the interval to *promote* anything. A wide interval may
  demote a PASS to a weak-lead; a favourable interval may never turn a REJECT into a PASS —
  that would be the same cherry-pick the gates exist to prevent.

## Seam this would plug into if it survives

`quant.experiment.gates` (report-only field alongside `deflated_sharpe_gate`) and
`quant.experiment.report`. **Proposed `src`/config change, not made here:** add
`tsbootstrap` to a `pyproject.toml` extra (it pulls only `narwhals` + `scikit-base`).
