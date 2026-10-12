# qs-pm7d · Risk-neutral density from irregular option quotes — design note

**P1. DATA-BLOCKED. Not implemented — deliberately.**

## The claim

Given option quotes at a set of strikes, the risk-neutral density (RND) of the underlying at
expiry is recoverable: by Breeden-Litzenberger, `q(K) = exp(rT) * d2C/dK2`. Real chains are
irregular — sparse strikes, wide and asymmetric spreads, stale quotes, missing wings — so the
second derivative must be regularised. The ticket compares three regularisers (a lognormal
mixture, a DeepONet operator, a quote transformer). It aligns directly with the live crypto
option seller VRP epic (qs-cob1, Deribit raw zone).

## Why no code

The mechanism *is* implementable offline: Black-76 gives closed-form prices for a lognormal
mixture, so "recover a known mixture from noisy synthetic quotes" is a genuine known-answer
test. But it would be a well-tested inverter with nothing to invert, and the design decisions
that actually matter — how to weight a quote by its spread, what to do with a crossed or
stale quote, where to truncate the wings — are **not decidable without seeing a real chain**.
Writing them from imagination and then testing them on synthetic quotes drawn from the same
imagination proves only self-consistency.

**Recommendation:** the first deliverable is a one-day chain pulled from Deribit's public
API, its quote pathologies characterised, *then* the inverter.

## Data contract

| Field | Requirement |
| --- | --- |
| **Axis** | option chain: `(asof_ts, underlying, expiry, strike, right, bid, ask, bid_size, ask_size, underlying_price, [open_interest])` |
| **Granularity** | one snapshot per decision moment. Daily close snapshots suffice for a first pass; the VRP epic will eventually want intraday |
| **Coverage** | >= 2 years, all listed strikes (not just near-the-money — the wings *are* the tail claim) |
| **PIT** | the snapshot timestamp must be the quote time, not the archive time. A chain stamped with the file's write time silently look-aheads by hours. Underlying price must come from the **same** snapshot, or put-call parity checks will fail for the wrong reason |
| **Quality gates** | crossed quotes (`bid > ask`) flagged not dropped; zero-bid options kept (they carry wing information); a butterfly non-negativity check `C(K-h) - 2C(K) + C(K+h) >= 0` per expiry, reported as a data-quality receipt before any fit |
| **Vendor — crypto (aligned with qs-cob1)** | **Deribit public API** — free, keyless, `/public/get_book_summary_by_currency` and `/public/ticker`. Snapshot-only: **no history**, so archiving must start now and accrues forward. Historical: Tardis.dev or Amberdata, order **$100-500/mo** (verify) |
| **Vendor — US equity index** | CBOE DataShop (per-day purchase, cheapest for a bounded study), ORATS or Polygon.io options (order **$200-1000/mo**, verify), OptionMetrics IvyDB (academic-grade, institutional pricing) |
| **Reachable from here?** | **No.** Deribit raw zone is on fornax; this container has no LAN. Deribit's public API is keyless and would be reachable through the proxy, but archiving vendor data into a research container is not this spike's call to make |
| **Storage** | a full US index chain is order 10^4 rows/day/underlying; two years of one index ≈ 10^7 rows — trivial in parquet. Crypto is smaller |

## What would have to be built

1. `raw/deribit/options/` (or extend the existing qs-cob1 raw zone) — an archive endpoint per
   ADR-0006, one file per snapshot, only-append.
2. A `DataProvider` supplying an `option_chain` requirement key, so `resolve_bundle` can
   inject it — a **new data axis**, not a new archive endpoint on an existing one.
3. The inverter itself, with the butterfly check as a *gate*, not a diagnostic.

Item 2 is the `src/quant` seam this needs and which this spike does not touch.

## Pre-registered decision rule

* **Family:** `option_implied_rnd`. Honest `n_trials` = number of regularisers x number of
  hyperparameter settings actually run, declared up front.
* **This is not an alpha claim.** The RND is an *input*. It must be judged as a
  reconstruction, not a strategy:
  * **Primary:** out-of-sample repricing error. Fit the RND on a strike subset, reprice the
    **held-out** strikes, and require median absolute error below the median half-spread of
    those strikes. Beating the spread is the only bar that means anything — an RND that
    reprices within the noise floor has added nothing.
  * **Secondary:** the fitted density must be non-negative and integrate to 1 within 1e-3 on
    **every** expiry, not on average. A single arbitrageable fit is a fail.
  * **Stability:** day-over-day RND changes must be smaller than the change implied by the
    underlying's own move — an unstable inverter will manufacture spurious skew signals.
* **REJECT** if the sophisticated regularisers do not beat the lognormal mixture on held-out
  repricing. That is a likely and completely satisfactory outcome: it retires the
  DeepONet/transformer arm and leaves a cheap baseline in place.
* Only *after* a PASS here may an RND-derived signal enter a family of its own, with its own
  `n_trials` and its own double gate.
