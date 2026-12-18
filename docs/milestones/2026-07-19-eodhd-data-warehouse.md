# 2026-07-19 · EODHD full-tier Data Warehouse + governance/monitoring

> A complete engineering chain from "data coverage retrospective" to "replayable data warehouse +
> governance/monitoring loop". The starting point was a gap map saying "we only downloaded 12 of 65
> markets, and only EOD prices". The end point: **a full archive of everything the current EODHD tier
> can reach is running long-term on fornax** (65+ exchange symbol lists + full-universe div/splits/
> sentiment + bulk/fund NAV/news), with a **data contract + idempotent replay + cron health monitoring +
> a dynamic doc/web monitoring page**. Along the way a **crossmodal sentiment/dividend research axis**
> branched off and was honestly REJECTed. **14 beads tickets (qs-v5l + the qs-0yn epic with 9 children +
> 4 resume tickets) all delivered, 6 PRs all merged autonomously.** The real deliverables are an accurate
> inventory baseline, a replayable contract, governance infrastructure, and one honest e2e.

---

## 1. Overview

| Dimension | Result |
| --- | --- |
| Starting point | A gap map of "12/65 markets, EOD only" → **reconcile against the real fornax inventory** first, then act |
| Orchestration topology | supervisor–worker: workers build cron/doc-web in isolated worktrees; the orchestrator is the single serial point of control for fornax deploys + building the archiver extensions |
| Compute/data | fornax (borrowed server, 7T disk with 6.2T free) + conda `zc` + EODHD paid tier (~100k calls/day) |
| Validation gate | `run_experiment` dual gate (crossmodal e2e) + contract validation + docsgov hard gate + layer discipline + real-data reconciliation |
| Final verdict | Data pipeline **fully wired**; all 4 crossmodal sentiment/dividend alphas **REJECT** (honest, consistent with priors) |
| Kept | Full-tier archiver (listsx/eodx/bulk/funds/news) + 8 data contracts + ADR-0006 + 3 readers/2 providers + cron health monitoring + dynamic warehouse monitoring page |

**Architecture proof**: before backfilling data, the crossmodal sentiment axis was run end to end on
**real fornax data** to the VectorEngine gate using `raw_ohlcv_panels` + the new providers. It
**honestly REJECTed 4 sentiment/dividend alphas** (S1 reversal +0.42 / S4 dividend −0.25), proving "the
new axis can really be consumed by alphas and the gate works", so it is not dead weight.

---

## 2. Research findings: correcting the framing + the inventory truth

### 1. The "gap" was half right, half wrong: **capability gap ≠ shipped inventory**

That map listed the **capability gap** against "what menu the EODHD key can subscribe to", not an
**inventory count** against "what is already on disk in fornax `data_lake`". The two systematically
disagree:

| Map says "not downloaded at all" | Measured on fornax | Judgment |
| --- | --- | --- |
| dividends | `div/US/` already 5,169 files | Map wrong, **already had it** |
| intraday 1m/5m/1h | `intraday/` ~545 symbols | Map wrong, **already had it** |
| Global indices .INDX / government bonds .GBOND | 1,669 / 105 | Map wrong, **already had it** |
| splits / news / fund NAV | none | Map right, really not downloaded |
| Non-US equity EOD (65 exchanges) | US only | Map right, real gap |

**Lesson anchor**: reconcile against inventory first; do not treat a vendor catalog as a to-do list.

### 2. Counterintuitive: `raw.py` at the time **did not consume** div/splits/sentiment at all

The only compliant reader read just `adjusted_close` from `eod/<EX>/<code>.parquet` plus
`symbol_lists`. So bars/panel could already load and the gap did not gate backtests; but it also meant
that **backfilling data without building a matching provider seam is dead weight**. That reframed the
task from "fill the holes" to "(1) write the contract precisely and prove it replayable; (2) backfill
only the gaps that can actually be consumed".

### 3. Probing what the current EODHD tier can reach (no guessing the API)

- `eod-bulk-last-day/US` → a whole exchange in one call, 50,253 rows; `eod/VFINX.US` → 637 NAV rows (fund
  = eod endpoint); `news?s=AAPL.US` → full text + per-item sentiment. **All three are downloadable on the
  current tier.**
- **Two documentation drifts caught**: sentiments are written as `.json` (not parquet); `_safe` only does
  `/`→`_`, and the share-class `.`→`-` is a **reader fallback**, not a write-side transform. Contract
  tests pin these as CI gates.

---

## 3. Experiment list

| Experiment | Verdict | Key numbers | In one sentence |
| --- | --- | --- | --- |
| crossmodal sentiment/dividend e2e (S1–S4) | **4/4 REJECT** | S1 reversal +0.42 / S2 change +0.27 / S3 attention −0.16 / S4 dividend −0.25 | Single-name sentiment timing is a **known REJECT**; the signal sits in the tails, so the right move is XS + extreme reversal. REJECT = the expected honest result; the point was to prove the axis is consumable |
| Real-data quality validation | PASS | AAPL sentiment 2147 rows (2016→yesterday), div 80 quarters ($0.26/$0.27 match reality), AA splits include a 1-for-3 reverse split + anomalous ratios | The reader matches the real vendor data contract, no crashes |
| Archive contract + replay tests | PASS | 5 tests | done.txt idempotency self-proves (second pass on the same key fetches nothing), per-endpoint paths pinned |

---

## 4. Architecture design and improvements (reusable)

- **ADR-0006 archive contract**: written down for the first time: tier scheduling
  (lists/listsx/t0/t1/t2/t3/bulk/funds/news), **`done.txt` idempotent replay** (rerun = refresh, no
  `--resume`), delisting freeze, per-endpoint path divergence, adjustment basis. CONTEXT.md gains the
  entries `archive endpoint / archive tier / adjustment basis`, distinguished from the existing
  `data axis`.
- **raw/bars/panel extension**: `raw.py` adds three read-time views `raw_dividends/raw_splits/
  raw_sentiments` + two providers `SentimentProvider/DividendProvider` (through `resolve_bundle`,
  PIT visible next day, `div_ttm` raw value, not a ratio).
- **Full-tier archiver**: `listsx/eodx --exchanges all` (fills the 65-exchange geographic gap) + `bulk`
  (whole-exchange daily, saves traffic) + `funds` (FUND-type NAV) + `news` (full text). Adds 5 contracts
  (eodhd_exchanges/global_eod/bulk_eod/us_fund_nav/us_news).
- **Single-process rate-limited orchestrator**: `wh_archiver.py --tiers lists,listsx,funds,t2,bulk,t3,news,eodx --exchanges all
  --loop --rate 900 --workers 16 --budget 98000`. **Key point: parallelism = one process with high
  concurrency, not multiple processes fighting over the same key.** Multiple processes would hit the
  EODHD ~1000/min ceiling and trigger 429s/a ban (an iron rule on a borrowed server).
- **Governance/monitoring**: cron-side `quant eodhd-health` (archive_health: freshness/completeness/drift
  checks against the contracts + idempotent repair); the dynamic `quant warehouse-report` generates the
  monitoring page `docs/deep/data-warehouse.md` from the live contracts + a fornax inventory snapshot,
  plus web `GET /api/reports/warehouse`.
- **fornax standalone deployment**: the archiver has no quant imports, so it is `scp`ed to
  `~/workspace/zc/wh_archiver.py` and run standalone, **without polluting the git checkout** (never
  touching the contended `main`).

---

## 5. Lessons

**Research discipline**

- **Capability gap ≠ shipped inventory**: when auditing data, reconcile against what is actually on disk;
  do not treat the vendor's "menu of what can be downloaded" as a "to-do of what should be downloaded".
- **Backfilling data requires a consuming seam**: a data axis not wired into a provider/`resolve_bundle`
  is dead weight; first ask "who consumes it, and how does it enter the bundle".
- **REJECT is a deliverable**: all-REJECT on single-name sentiment timing matches the repo's prior; an
  honest negative result plus proof that the axis is consumable is the value of this round's e2e.

**Engineering orchestration**

- **Narrow scope so "full" is reachable the same day**: full-universe sentiments (5500 × weight 10 = 55k)
  would overflow the daily limit; narrowed to the liquid universe (543 names, sp500 + ETFs), div +
  splits + sentiment finished the same day, and the micro-cap full backfill was left as low-value
  background work. Do not let "full" mean blocked.
- **Single-process rate limiting vs multi-process key contention**: on a borrowed server with a shared API
  key, "parallel" must mean one process with high concurrency (workers 16 + rate 900 < the 1000
  ceiling); running multiple processes would trigger rate limiting or a ban.
- **Probe the endpoint before writing code**: for bulk/fund NAV/news, send a few probes first to confirm
  the response shape (schema), then build the tier. Not guessing the API saves rework.
- **Run all gates locally before wrapping up**: this repo has dense CI gates (ruff format `--check .` /
  layer discipline L0 paths / the three docsgov gates changelog+inventory+impact). **Run the full set
  once before pushing**; do not wait for CI feedback one gate at a time (3-4 min a round, very slow).
  docsgov's `changelog-missing` (src changes must be logged), `inventory-missing` (new pages must be
  registered in docsgov.json), and `impact` (a cli.py change must touch capabilities+getting-started in
  the same PR) are the three that trip people most.

**Collaboration process**

- **Workers must be strictly isolated in their own worktree**: of two parallel workers, one mistakenly
  worked in the **primary checkout**; its `git add -A` swept the user's uncommitted WIP (podD) into its
  commit and left the primary checkout on the worker branch, causing cross-PR contamination. Lesson:
  workers touch only their own isolated worktree; before merging, the orchestrator greps the primary
  checkout and checks the branch is back in place.
- **Merge order = conflict order**: the 6 PRs share `changelog.md`/`cli.py`/`docsgov.json`; go in
  dependency order, one at a time: "merge origin/main → resolve conflicts → push → merge". For
  "both sides add an entry" conflicts like changelog, delete the three marker lines and keep both sides.
- **No branch protection ≠ exempt from gates**: main has no required checks, but you should still pass
  all gates locally before merging; the post-merge push triggers a main CI recheck.

---

## Appendix: related tickets and PRs

- **Tickets**: `qs-v5l` (contract tests), epic `qs-0yn` (.1 all-exchange / .2 bulk / .3 funds / .4 news /
  .5 backfill / .6 orchestrator / .7 cron / .8 doc-web / .9 refresh), resume tickets `qs-tcl/gsu/3w1/byn`.
- **PRs**: [#333](https://github.com/ChiChasesCheese/Quant-Stroller/pull/333) (contract/spec),
  [#334](https://github.com/ChiChasesCheese/Quant-Stroller/pull/334) (replay tests),
  [#335](https://github.com/ChiChasesCheese/Quant-Stroller/pull/335) (reader/provider/e2e),
  [#336](https://github.com/ChiChasesCheese/Quant-Stroller/pull/336) (archiver full-tier tiers),
  [#337](https://github.com/ChiChasesCheese/Quant-Stroller/pull/337) (doc/web monitoring),
  [#338](https://github.com/ChiChasesCheese/Quant-Stroller/pull/338) (cron health monitoring).
- **Further reading**: [data warehouse status page](../deep/data-warehouse.md),
  [data governance](../deep/data-governance.md), ADR-0006 (EODHD raw archive contract).

## Related pages

| Direction | Pages |
|---|---|
| Upstream | [Milestones index](index.md) · [ADR-0006](../adr/0006-eodhd-raw-archive-contract.md) |
| Downstream | [Data warehouse status](../deep/data-warehouse.md) · [Data governance](../deep/data-governance.md) |
| Same domain | [Data pipeline](../deep/data-pipeline.md) · [2 · Data plane](../architecture/data-flow.md)

## Further reading

- **Source:** [`warehouse_report.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/warehouse_report.py) · `config/data_contracts/`
