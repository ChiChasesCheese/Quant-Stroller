# EODHD raw archive contract: tier scheduling + done.txt idempotent replay + per-endpoint paths

2026-07-18. `scripts/eodhd_archive.py` is the **sole writer** of `raw/eodhd/`, and
`src/quant/data/raw.py` is the **sole reader** (enforced by `test_layer_discipline`). The archive
stopped midway through t2 on 2026-07-13 (div partly done, splits/sentiments never run). In the
retrospective we pinned down this contract, which had taken shape but was never written down, so
that resuming and adding endpoints have something to stand on.

## Decision

**1. Tier scheduling (fetch scheduling).** The archive runs in tiers; `--tiers` defaults to
`lists,t0,t1,t2,t3`:

| tier | endpoint | universe |
|---|---|---|
| `lists` | `exchange-symbol-list/<EX>` → `symbol_lists/<EX>.json` | US(+delisted)/FOREX/CC/GBOND/INDX |
| `t0` | intraday 1m/5m/1h | current S&P500 constituents + 22 CORE_ETF + 10 FX_MAJOR + 12 CC_TOP |
| `t1` | full-history EOD | US{Common/ETF/Preferred} listed **and delisted** (no survivorship bias) + all FOREX/CC/GBOND/INDX |
| `t2` | div + splits (`from=1990-01-01`, full replace) | US stock set |
| `t3` | sentiments (incremental, `from=2015-01-01`) | US Common Stock, listed |

Credit weights `{list:1, eod:1, div:1, splits:1, intraday:5, sentiments:10}`; daily budget
`--budget` (default 90k), self-calibrated every 250 requests against the true value of
`/api/user`.`apiRequests` (`spent=max(local,server)`, so a wrong weight guess cannot blow the
real cap); with `--loop`, when exhausted it sleeps until 00:10 UTC the next day and continues.

**2. done.txt idempotent replay (replay contract).** **There is no `--resume` flag: a rerun is a
refresh.** Each worker first computes a `key` and does `if key in self.done: return`; on
completion `_finish` appends a line to `_state/manifest.jsonl` and writes the key to
`_state/done.txt` (at startup `self.done = set(done.txt)`). What to fetch is a pure function of
`(file exists? delisted? max stored date)`. The month/day stamp in the key is the freshness
throttle gate:

- `eod/<EX>/<code>` (delisted, **frozen**, no date so never refetched) or
  `eod/<EX>/<code>/<YYYY-MM-DD>` (listed, daily)
- `div|splits/US/<code>` (delisted, frozen) or `.../<code>/<YYYY-MM>` (listed, monthly)
- `intraday/<interval>/<sym>/<YYYY-MM-DD>`; `sentiments/US/<code>/<YYYY-MM>`; `list/<EX>/<YYYY-MM>`

**Replay granularity = per-symbol-per-endpoint, not per-row**: a key is written only **after**
the whole series has been fetched and written to disk; an interrupted symbol leaves no key, and
the next round refetches the whole ticket. EOD incremental refetch uses an `OVERLAP_DAYS=7`
window and runs `_basis_matches` (close/adjusted_close differ by <1e-3): match → append; vendor
restated across a split/dividend → refetch the whole symbol, so **a single file never mixes two
adjustment bases**.

**3. Per-endpoint paths and file names (deliberately divergent, not unified).** File-name
conventions differ by endpoint, the reader is already adapted to them, and **existing data is not
renamed**:

On the write side, file names always go through `_safe(code)`, which **only maps `/` → `_`**
(FOREX/CC `EUR/USD`→`EUR_USD`) and **leaves `.` alone**.

- `eod/<EX>/<code>.parquet`: **no exchange suffix**. Columns: `date, open, high, low, close,
  adjusted_close, volume`. This is the only endpoint `raw.py::raw_bars` reads. The share-class
  `.`→`-` (e.g. `BRK.B`→`BRK-B`) is a **fallback in the `raw.py` reader** (aligning research
  symbol ↔ EODHD Code; EODHD's Code is already `BRK-B`), **not a write-side `_safe`
  conversion**.
- `div/US/<code>.json`: no suffix; fields include `date, value, unadjustedValue, currency,
  period, *Date`.
- `splits/US/<code>.json`: (new endpoint) mirrors the div convention.
- `intraday/<interval>/<sym>.US.parquet`: **with a `.US` suffix** (unlike eod); `raw.py` does not
  read it.
- `sentiments/US/<code>.json`: (new endpoint) the `sentiments` endpoint writes JSON (not
  parquet), with incremental per-day dedup; `raw.py` does not read it.

## Key trade-offs (why it is this way, do not "fix" it)

- **splits are not on the bars critical path**: `raw.py` relies on EODHD `adjusted_close` (splits
  are already baked into the adjusted price) and **does not read the splits table**. Archiving
  splits is only for corporate-actions completeness + independent adjustment rebuilds / audit of
  EODHD's adjustments; **low priority, off the critical path**.
- **More div keys than files is normal**: a symbol with no dividends is also marked done
  (`path=None, count=0`); 13,472 keys against 5,169 files is exactly this.
- **Freezing delisted symbols** is deliberate: history no longer changes, and freezing the key
  avoids refetching every round. It is what lets the budget and a survivorship-free universe
  coexist.
- **Idempotence comes from an append-only log, not a DB**: isomorphic to ADR-0004 (experiment
  ledger = event log), a single writer on fornax, `tail`-able, rsync-able, and no RDBMS.
- **The physical root `~/workspace/zc/data_lake` is not renamed for now** (as stated in
  ADR-0002); the code uses `$QUANT_RAW_ROOT`.

## Consequences

- Resuming the stalled run: `eodhd_archive.py --tiers t2,t3 --loop` completes div and runs
  splits+sentiments; t1/lists are already complete and are skipped idempotently.
- New endpoints (splits/sentiments) must follow this path convention and reuse
  `_finish/done.txt`; a new reader seam goes through `raw.py` rather than opening files directly.
- The archiver is a vendor-private writer, decoupled from the `DataSource` normalization seam
  (raw→bars); a new vendor = a new `raw/<vendor>/` partition + adapter.
