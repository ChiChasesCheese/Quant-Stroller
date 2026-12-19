## 2026-08-30 · CBOE totalpc.csv frozen at 2019: the reader no longer silently hands out a truncated series (no ticket, #712; lead surfaced by PR #633)

- **Fix**: `PCR_TOTAL` / `CBOE_OPT_VOL`, served by `quant.data.macro.sources.cboe_volume_src`, read
  a mirror of CBOE's `totalpc.csv` that **stopped updating on 2019-10-04**, while the CDN kept
  answering HTTP 200 with 3253 well-formed rows of history. **A 200 is not proof of liveness**, which
  is why no layer noticed for nearly seven years (valid schema, monotonic, no NaN; the structural
  audits all passed). New `quant.data.macro.base.StaleFeedError` and `require_fresh_feed`: when the
  requested window **extends past** the source's last observation and that is stale beyond a
  threshold, an exception is raised instead of silently truncating; a historical window that lies
  entirely **inside** the frozen span is answered normally (otherwise the gate would also lock out
  an intact 2006-2019 archive). An exception was chosen deliberately over a log warning: the nightly
  `macro-ingest` log is exactly the channel that had been dead for seven years, and this is the same
  fail-loud posture as `RawUnavailableError`. Probe `tests/probes/test_cboe_frozen_feed.py` (with a
  positive control: feed it a same-shape CSV that was still updating yesterday and the gate must
  stay quiet).
- **Change**: the CBOE numerator leg of `quant.data.macro.sources.structure_ratio_src` goes through
  the same gate. `US_DERIV_SPOT_VOL_RATIO` is **structurally impossible** to have post-2019
  observations today: the numerator is frozen, the denominator (SPY volume) runs to today, and the
  CME leg answers HTTP 403 to this host. The distinction between an injected test leg (a
  zero-argument callable) and the default leg (which needs the requested window) now uses a `None`
  sentinel instead of an `is` comparison on a bound method, since attribute access builds a new
  bound-method object every time.
- **Known boundary**: CBOE's **daily** JSON (`.../market_statistics/daily/<YYYY-MM-DD>_daily_options`)
  is live (measured 200 on 2026-08-30, includes `TOTAL PUT/CALL RATIO`) and the repo already has
  `parse_cboe_daily_options`, but **no source calls it**. Wiring it in means a day-by-day backfill of
  about 1700 days, which is a separate matter from "refuse to serve a dead mirror" and is not part of
  this change. Evidence: `research/data_recon/probe_results.json`.
