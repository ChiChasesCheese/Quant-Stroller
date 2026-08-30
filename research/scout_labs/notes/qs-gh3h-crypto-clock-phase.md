# qs-gh3h · Crypto perp clock-phase predictability — design note

**P2. DATA-BLOCKED *here*, but the cheapest of the six to unblock. Not implemented — and the
reason is not the data.**

## The claim

Algorithmic execution clusters on round clock boundaries (the hour, the five-minute, the
quarter-hour), producing periodic volatility and short-horizon return predictability in perp
futures. The scout verdict correctly notes this is a *different mechanism* from the
already-REJECTed `intraday_reversal_*` family (volatility reversal), so it is not a repeat
of a closed direction.

## Why no code — and it is not the usual reason

The mechanism reduces to: bucket returns by minute-of-hour, test whether the bucket means
differ from zero. The only non-trivial content is the multiple-testing correction across
~60 buckets and a block permutation test to respect autocorrelation. That is roughly 40
lines, of which the interesting half is **generic** — it belongs in
`quant.experiment`, not in a clock-phase module.

Writing a clock-phase module now would produce a thin wrapper around a `groupby` and would
still need the whole data path built before it could say anything. **The honest deliverable
for this ticket is the data scoping below, plus the observation that its statistical core is
a reusable permutation test the repo should own anyway.**

## Data contract

| Field | Requirement |
| --- | --- |
| **Axis** | 1m OHLCV bars for perp futures, several venues |
| **Vendor** | **Free.** Binance `GET /fapi/v1/klines` and OKX `GET /api/v5/market/history-candles` both serve 1m klines with multi-year history, keyless, rate-limited. The repo already has `ccxt` and defaults to `okx`. **Cost: 0** |
| **Volume** | 1m bars, 6 symbols, 3 years ≈ 9.5 M rows — a few hundred MB in parquet. Trivial |
| **PIT** | bars are naturally PIT; the trap is the **timestamp convention**. `CONTEXT.md` is explicit: a bar's timestamp is its **close**, interval `(start, end]`. Binance and OKX both stamp klines with the **open** time. Normalising that is the adapter's job, and getting it wrong shifts every bar by one minute — which, for a study whose entire subject is *minute-of-hour*, does not degrade the result, it **inverts** it |
| **Venue clock** | the phase effect is about *exchange* time. Venue clock skew and the exchange's own maintenance windows must be checked, not assumed |
| **Costs** | perp taker fees ~5 bps/side plus funding. A one-minute-horizon signal must clear ~10 bps round trip. The repo's own history says the cost wall kills this class; the effect must be **large** to survive, and that should be stated before the test, not discovered after |
| **Reachable from here?** | Data source: yes, in principle (public, keyless, proxy-reachable). Archiving it: **no** — that is a fornax raw-zone change under ADR-0006, and this spike does not touch the data plane. The repo's existing `IntradayStore` path additionally depends on the revoked `EODHD_API_KEY` |

## What would have to be built

1. `raw/binance/klines_1m/` (or extend the ccxt path) — an archive endpoint.
2. A generic **block permutation test** in `quant.experiment` — circular block shuffle of the
   phase labels, preserving autocorrelation, giving an exact null for "no phase effect". This
   is the piece worth building regardless of this ticket's fate.

## Pre-registered decision rule

* **Family:** `crypto_clock_phase` — one family for all phase definitions and all symbols.
  (Note: an earlier closed ticket `qs-9hf` used this exact family name for work that never
  reached `main` — see the qs-zn6a reconciliation findings. Any cumulative `n_trials` on that
  name must be checked before a new run, not assumed to be zero.)
* **Honest `n_trials`:** `{minute-of-hour, minute-of-5, minute-of-15} x {6 symbols} x
  {return, volatility}` = **36**.
* **Primary criterion:** the phase effect must survive a **block permutation test** at the
  36-trial-corrected level, and it must be **net of taker fees and funding**. Gross-only
  results are not reportable for a one-minute-horizon signal.
* **Secondary (the falsifier that matters):** the same phase must be significant on **at
  least 4 of 6 symbols** and in **both halves of the sample**. A microstructure artifact of
  one venue's matching engine is not an edge; it is a venue fact.
* **REJECT** if it survives gross but not net — and say so plainly, since that is the
  outcome the repo's cost-wall history predicts. A REJECT here is worth the run precisely
  because the data is free.
