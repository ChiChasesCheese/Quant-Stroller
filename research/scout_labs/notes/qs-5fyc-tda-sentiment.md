# qs-5fyc · TDA clustering + news-sentiment diversification — design note

**P3. DATA-BLOCKED *and* colliding with a twice-falsified repo conclusion.
Recommendation: leave closed for now. Not implemented.**

## The claim

Cluster assets by a topological (persistent-homology) distance rather than correlation or
Euclidean distance, adjust the clustering by news sentiment, and build a more robust
diversified portfolio. The paper reports consistent outperformance against
correlation-distance and Euclidean-distance baselines.

## Why this should not be built now — two independent reasons

**1. The direction is already twice-falsified in this repo.**
`project_batch_harness` records diversification-as-the-solution as *"两级证否"* (falsified at
two levels), and the qs-kuuy series (commit `d75dd424`) concluded that a single cross-section
of **pure price-volume** cannot self-diversify. TDA distance is computed from the same
returns matrix as the correlation distance — it is a **new metric, not a new axis**. A
nonlinear re-reading of an input that has already been shown insufficient lands squarely
inside the closed space. Building it would mean shipping a well-tested implementation of a
direction the ledger has already shot at twice.

**2. The one genuinely orthogonal ingredient is not ready.**
The sentiment axis is the only part of this proposal that is *not* price-volume, and it is
still under construction (qs-554v / qs-0yn.4). Without it, this reduces to reason 1.

**Corrected fact:** the ticket says the TDA dependency is a blocker
(*"TDA 依赖(gudhi/ripser)+ 复杂度较高"*). Checked today with `uv pip install --dry-run`:
`gudhi==3.13.0` installs as **one** package and `ripser==0.6.15` as three. Neither is a
blocker. (`giotto-tda` **would** be — it pins `scikit-learn==1.3.2` and would downgrade the
repo's 1.8.0 globally; do not take it.) The stated blocker is false; the real blockers are
the two above.

## If it is revisited anyway — data contract

| Field | Requirement |
| --- | --- |
| **Axis 1 (have)** | daily returns panel, PIT membership — `ohlcv_panels("us.stock")` |
| **Axis 2 (missing, the whole point)** | per-asset news sentiment, daily, PIT-timestamped to **publication** time. This is the qs-554v / qs-0yn.4 axis |
| **PIT for sentiment** | the publication timestamp, not the vendor's ingest or revision timestamp. Vendors routinely restate sentiment scores; a restated score backfilled onto its original date is a look-ahead |
| **Vendor candidates** | whatever qs-554v settles on — this ticket must **consume** that decision, not open a second sentiment procurement |
| **Library** | `gudhi` (1 package) or `ripser` (3 packages), both fine. **Not** `giotto-tda` |
| **Compute** | persistent homology on rolling windows of a few hundred names is the expensive step; fornax GPUs do not help (it is CPU/combinatorial). Budget for it |

## Pre-registered decision rule — if revisited

* **Re-scope it as a sentiment ticket, not a TDA ticket.** The question worth asking is
  "does sentiment add diversification information beyond the correlation matrix?", and TDA
  is one candidate way to combine them, not the claim itself.
* **Family:** must be checked against the `qs-kuuy` families before opening. If the
  construction is price-volume-only, it belongs to the **existing** family and inherits its
  cumulative `n_trials` — it does not get a fresh budget by changing the distance metric.
* **Mandatory ablation, run first:** TDA distance on price-volume **alone**, against a
  correlation-distance baseline. If that does not beat the baseline, the sentiment arm is
  the only live hypothesis and the TDA arm is dropped — no further trials charged to it.
* **Primary criterion:** out-of-sample realised volatility and max drawdown of the resulting
  book versus (a) equal weight, (b) correlation-clustered risk parity. Beating (a) is not
  interesting; beating (b) is the bar.
* **REJECT** — the expected outcome — must be written into `research/rejected/` as a third
  data point on the same conclusion, so the next scout round that surfaces a topological
  diversification paper can be closed by citation instead of by another implementation.
