# `research/scout_labs/` — isolated spikes for the 16 restored scout tickets

> **Nothing in this tree produces a verdict.** No Sharpe, no IC, no PASS/REJECT, no ledger
> row, no `run_experiment` call, no `n_trials` charged. That is not modesty — it is the only
> defensible position, because the container these spikes were written in has **no judgeable
> market data**: the fornax raw zone is unreachable (`RawUnavailableError`), `EODHD_API_KEY`
> is revoked (401 on every route, 2026-08-30), and a Sharpe computed on synthetic or
> Yahoo-convenience data would be *worse than nothing* — it is exactly the cherry-pick
> `docs/for-agents.md` rule 5 forbids.
>
> Synthetic data appears here for **one** purpose: proving the code computes what its closed
> form says it computes. Every such test carries `_synthetic_only`, a known-answer oracle, or
> both, and says so in its own docstring.

## What a spike is

One directory per idea. Inside: a clean, typed module implementing the *mechanism*, a
`README.md` stating the claim / what is stubbed / what data a verdict needs / the
**pre-registered** decision rule, and tests under `tests/scout_labs/<slug>/`.

Deliberate isolation:

* nothing here is imported by anything in `src/quant`;
* nothing here registers a `Factor` / `Strategy` / `DataSource` / `BaseBroker`;
* nothing here imports `quant.*` at all, so `tests/architecture/test_research_imports_resolve.py`
  has nothing to resolve and the spikes stay portable;
* where a spike would eventually need a `src/quant` seam, that is written down in its README
  as a **proposal** and not made.

Tests live under `tests/scout_labs/` (not beside the module) because `pyproject.toml` sets
`testpaths = ["tests"]` — a test under `research/` would never run. The repo already imports
research modules from `tests/` (`tests/backtest/test_exit_backtest.py`,
`tests/papertrack/test_dryrun_book_suite.py`, …), so this follows the existing layout rather
than inventing one.

## Triage of the 16 `scout-restored` tickets

`BUILDABLE-NOW` = pure math/algorithm, verifiable on synthetic data with the installed libs.
`DATA-BLOCKED` = mechanism clear, but judging it needs an axis this repo cannot reach.
`NOT-AN-IMPLEMENTATION` = the ticket asks for a decision or a diagnostic, not code.

| Ticket | P | Direction | Class | Built | Why |
| --- | --- | --- | --- | --- | --- |
| **qs-i14g** | 3 | RMT / Marchenko-Pastur covariance denoising | BUILDABLE-NOW | ✅ `rmt_denoise/` | Closed-form MP law; the null (iid panel) and a planted factor are both constructible, so correctness is fully provable offline |
| **qs-z5bn** | 3 | Block-bootstrap CI for Sharpe / DSR | BUILDABLE-NOW | ✅ `sharpe_block_bootstrap/` | Resamplers have exact oracles (Lo iid SE; AR(1) long-run variance). Also carries the library evaluation the ticket asked for |
| **qs-g6ri** | 1 | Conformal-width-scaled fractional Kelly | BUILDABLE-NOW | ✅ `conformal_kelly/` | Split conformal has a *finite-sample* coverage theorem — testable directly; Kelly has a closed-form argmax. No new data axis |
| **qs-9m4h** | 2 | Spectral-mass trend signal + cost-optimal span | BUILDABLE-NOW | ✅ `spectral_mass_trend/` | Wiener-Khinchin and Parseval give exact identities; the AR(1) net-Sharpe closed form can be checked against a Monte-Carlo run of the rule itself |
| **qs-3c2x** | 3 | Shadow-before-swap paired-NLL model replacement | BUILDABLE-NOW | ✅ `shadow_swap_gate/` | An anytime-valid e-process has a provable type-I bound (Ville) — Monte-Carlo verifiable with no market data at all |
| **qs-zn6a** | 1 | scout verdicts ↔ bd have no reconciliation | NOT-AN-IMPLEMENTATION | ✅ `verdict_recon/` | A process defect, not a mechanism. Deliverable is a re-runnable diagnostic + the concrete list of lost / silently-failed / unaudited items. **No ticket was created or mutated by this agent** |
| **qs-63hw** | 2 | 3 scout holds invisible to `bd ready` | NOT-AN-IMPLEMENTATION | ✅ (same script) | The ticket says so itself: *"本票不是实现票, 不该被 claim 去写代码"*. Each hold wants one human sentence. The diagnostic reports them; it found the count is now **9 holds, not 3** |
| **qs-sx7m** | 1 | CD-DFM characteristic-driven latent-factor covariance | BUILDABLE-NOW | ❌ | Estimator is an IPCA-style alternating least squares — noiseless exact recovery is a clean known-answer test. Not built: budget. Highest-value unbuilt item |
| **qs-j3bf** | 3 | Correlation-spectrum collapse + vol-rank Markov persistence | BUILDABLE-NOW | ❌ | Block-correlation matrices give known eigen-answers; Markov transition recovery is a standard estimator test. Not built: budget, and it shares eigen machinery with `rmt_denoise/` |
| **qs-4tvv** | 4 | MFCCA multifractal risk functional | BUILDABLE-NOW | ❌ | Buildable (mono-fractal known answer via fBm; sign discrimination on anti-correlated pairs) but **judged not worth building now** — see "Deliberately not built" below |
| **qs-pm7d** | 1 | Risk-neutral density from irregular option quotes | DATA-BLOCKED | 📝 note | Inversion math is self-contained (Black-76 known answers, Breeden-Litzenberger butterfly non-negativity), but *every* judgement needs a real option chain. Deribit raw zone is fornax-only |
| **qs-sj82** | 2 | 10-K / Item 1A risk-factor sentiment | DATA-BLOCKED | 📝 note | Needs a `raw/edgar_fulltext` archive endpoint that does not exist. The repo has structured EDGAR (SUE/PEAD), no text axis |
| **qs-gh3h** | 2 | Crypto perp clock-phase predictability | DATA-BLOCKED | 📝 note | Needs 1m/5m intraday crypto bars; `IntradayStore` is off-host and the EODHD key is revoked. The estimator is a harmonic regression — thin without data |
| **qs-ero3** | 3 | Perp liquidation-cascade branching ratio | DATA-BLOCKED | 📝 note | Needs a liquidation event stream (okx/Binance forced-order feed) that is **not archived anywhere in this repo** and is not reconstructible from OHLCV |
| **qs-pe4t** | 3 | DEX wallet informedness persistence | DATA-BLOCKED | 📝 note | Needs full-depth on-chain message reconstruction (the paper uses 17.1B messages). A data-cost spike must come before any code |
| **qs-5fyc** | 3 | TDA clustering + news-sentiment diversification | DATA-BLOCKED | 📝 note | Two blockers: the sentiment axis is still being built (qs-554v / qs-0yn.4), and the direction collides with a twice-falsified repo conclusion — see below |

Built: **5 mechanism spikes + 1 diagnostic**. Design notes: **6**. Unbuilt but buildable: **3**.

### Dependency facts checked, not assumed

Verified today through the agent proxy with `uv pip install --dry-run` (nothing was actually
installed into the worktree `.venv`; probes used `uv run --with`):

| Package | Installable here | Note |
| --- | --- | --- |
| `tsbootstrap` 0.7.2 | yes — 3 new packages, no `statsmodels` | ships Politis-White auto block length **and** `ACI`/`AgACI`/`EnbPI` conformal intervals → serves qs-z5bn *and* qs-g6ri |
| `gudhi` 3.13.0 | yes — 1 package | relevant to qs-5fyc |
| `ripser` 0.6.15 | yes — 3 packages | relevant to qs-5fyc |
| `giotto-tda` | resolves, but **downgrades `scikit-learn` to 1.3.2** | would be a repo-wide regression; do not take it |
| `lightgbm`, `statsmodels`, `hypothesis` | not installed | not needed by any spike here |

The ticket text for qs-5fyc says "TDA 依赖(gudhi/ripser) … 复杂度较高" — that half of the
blocker turns out to be **false**: both install cleanly. The real blocker is the data axis
and the prior-art collision.

## Correction found mid-flight: three of these were already built once, on a branch that never merged

The `verdict_recon/` diagnostic turned up something that changes how this batch should be
read. Three of the sixteen tickets have **closed predecessors** whose deliverables are not on
`main`:

| Open ticket | Closed predecessor | close_reason claimed | On `main` today |
| --- | --- | --- | --- |
| qs-i14g | `qs-bc9` (closed 2026-07-18) | `rmt_denoise_cov` + `FactorModel.fit(rmt_denoise=)` | **no** |
| qs-z5bn | `qs-qst` (closed 2026-07-18) | `src/quant/experiment/tsbootstrap.py`, 7 hermetic tests | **no** |
| qs-gh3h | `qs-9hf` (closed 2026-07-18) | `src/quant/alpha/clock_phase.py`, 10 hermetic tests | **no** |

All three (plus five more tickets) were closed against commit `7844edcc`, which lives only on
`origin/feat/scout-fanout-qs-i2c` and **is not an ancestor of `main`**. Roughly 1 500 lines of
implementation and eleven test files are stranded there. Full evidence and the reproducing
commands are in `verdict_recon/README.md` §C.

Consequences for this batch, in order of importance:

1. **The open tickets are correct to be open.** `main` genuinely contains none of that code,
   so qs-i14g / qs-z5bn / qs-gh3h are real gaps, and the spikes here are not duplicates of
   anything in the tree. The pre-merge `grep main` discipline was followed and came back
   clean — the collision is with a *ticket record*, not with code.
2. **Someone should triage that branch before more work lands on these tickets.** Either
   merge it (after review — it is six weeks stale and predates the qs-6yyk shrink campaign)
   or re-open the eight tickets. This agent did neither; it is a supervisor decision.
3. **`family=crypto_clock_phase` may already carry cumulative `n_trials`.** qs-9hf's
   close_reason records a synthetic `run_experiment` REJECT under that name. Any future
   clock-phase run must read `family_history` before assuming a fresh budget — the
   qs-gh3h note says so explicitly.

## Deliberately not built (a well-argued "don't build this" is a deliverable)

* **qs-5fyc — TDA + sentiment diversification.** Two independent reasons. (1) The repo has
  already falsified *diversification as the solution* twice (`project_batch_harness`
  records it as "两级证否"), and the qs-kuuy series concluded that a single cross-section of
  pure price/volume cannot self-diversify. TDA distance is a nonlinear re-reading of the same
  correlation matrix — it is a new *metric*, not a new *axis*, so it lands in the space that
  is already closed. (2) The one genuinely orthogonal ingredient is the sentiment axis, and
  that axis is still under construction. Building a TDA clustering module now would produce
  a well-tested implementation of a direction the ledger has already shot at twice.
  **Recommendation: leave closed until the sentiment axis lands, then re-scope as a
  sentiment ticket, not a TDA ticket.**
* **qs-4tvv — MFCCA.** Buildable and it would test cleanly, but it is P4, it is a *third*
  covariance-replacement in the same batch (qs-i14g and qs-sx7m are the other two, both
  higher priority), and the honest reading of the ticket is that it is a more abstract
  variant of the same "better risk functional" idea. Depth beats breadth: shipping a proven
  MP denoiser is worth more than three half-proven covariance re-writes.
  **Recommendation: park behind qs-i14g's verdict.** If MP denoising is REJECTed on real
  data, MFCCA is very unlikely to rescue the direction; if it PASSes, MFCCA becomes a
  well-posed follow-up with a benchmark to beat.
* **qs-gh3h — crypto clock-phase.** The mechanism reduces to a groupby on minute-of-hour
  plus a multiple-testing correction across ~60 phase buckets. Implementing that offline
  would add ~40 lines of code whose only interesting content (the permutation test) is
  generic. It is not worth a spike; it is worth **one paragraph of data scoping**, which the
  design note provides.

## Contents

| Path | Ticket | Kind |
| --- | --- | --- |
| `rmt_denoise/` | qs-i14g | mechanism spike |
| `sharpe_block_bootstrap/` | qs-z5bn | mechanism spike + library evaluation |
| `conformal_kelly/` | qs-g6ri | mechanism spike |
| `spectral_mass_trend/` | qs-9m4h | mechanism spike |
| `shadow_swap_gate/` | qs-3c2x | mechanism spike |
| `verdict_recon/` | qs-zn6a, qs-63hw | re-runnable diagnostic |
| `notes/` | pm7d, sj82, gh3h, ero3, pe4t, 5fyc | design notes + data contracts |

## Running them

```bash
uv run pytest tests/scout_labs -q            # all spikes
uv run pytest tests/scout_labs/rmt_denoise -q
uv run python -m research.scout_labs.verdict_recon.verdict_ticket_recon   # the diagnostic
```
