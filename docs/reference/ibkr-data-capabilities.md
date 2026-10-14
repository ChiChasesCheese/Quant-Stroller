# IBKR as a data source — measured, not documented

What the paper gateway actually hands over, established by four probe rounds against a live
connection rather than by reading IB's documentation. Every number here is reproducible:

```bash
bash scripts/ib_gateway.sh up paper
uv run python research/ib_data_capability_probe.py      # round 1 — the inventory
uv run python research/archive/ib_probe_round2.py       # round 2 — permission vs limitation (archived)
uv run python research/ib_probe_round3c_futures.py      # round 3 — futures depth and breadth
uv run python research/ib_archive.py                    # the archive itself
```

## The inventory

| Capability | Available | Measured |
|---|---|---|
| Equity/ETF daily bars | **yes** | 5025 bars, 2006-08-07 → 2026-07-30 (a hard 20-year window) |
| Equity/ETF total return (`ADJUSTED_LAST`) | **yes** | dividend-adjusted, same depth as `TRADES` for the same name |
| Depth, per instrument | **uneven** | 14 of 18 ETFs get the full 20y; **rates are truncated** (see below) |
| Option chain enumeration (`reqSecDefOptParams`) | **yes** | SPY: 39 blocks, 35 expirations, 489 strikes |
| Option contract resolution | **yes** | `reqContractDetails` resolves a real strike/expiry pair |
| **Option historical bars** | **no** | `No market data permissions for AMEX OPT` |
| **Option quotes, even delayed** | **no** | `requires additional subscription for API` |
| Futures, live and expired | **yes** | 17/17 markets across six sectors |
| Futures archive depth | **2 years of contracts** | oldest = ES 202409; ES 202406 → `No security definition` |
| Spliced futures span | **~2.85 years** | earliest bar reachable ≈ 2023-09-29 |
| `CONTFUT` continuous series | technically yes, **useless** | capped at 1024 bars (2022-06 →) whatever duration you ask |

## The two findings that matter

**Options are a permission, not a limitation.** Round 1 reported "0 bars" for an option and it
would have been easy — and wrong — to write that up as "IB cannot give us options data". The
contract resolved perfectly; what failed was entitlement. The distinguishing evidence is the error
string itself: an unresolvable contract answers `No security definition has been found`, whereas
this answered `No market data permissions for AMEX OPT`. Options are therefore a **purchase
decision** (an OPRA subscription), not a closed door — which matters because volatility selling is
the one premium class documented in the Sharpe range a 20% target needs.

**Futures are broad but short.** `reqContractDetails(includeExpired=True)` enumerates every
contract IB still knows, and across ES, CL, ZC and 6E the oldest is consistently 2024-08/09: IB
keeps roughly two years of expired *contract definitions*, each carrying about a year of its own
bars. A spliced continuous series therefore reaches back about 2.85 years and no further.

That length is the whole story, because the gate is length-driven:

| Span | Sharpe bar at 1 pre-registered trial |
|---|---|
| **2.85y — IB futures, spliced** | **1.285** |
| 5y | 0.969 |
| 10y | 0.685 |
| 22.6y | 0.455 |

A 20%-a-year target at 15% vol is Sharpe 1.18, which needs **3.4 years** to establish. IB's futures
archive is 0.55 years short of that — and worse, its bar (1.285) sits *above* the target's Sharpe
(1.18), so this dataset **cannot confirm the target even if the target is real**. It can only
confirm something better than what is being asked for.

What the futures archive *can* do is measure things that are not Sharpe claims: the basis between
the untradable INDX price indices earlier studies used as stand-ins and the real contracts, and
**carry**, which a price index structurally cannot express.

## History depth is not uniform, and the short ones are the ones you need

Asking all 18 ETFs for `20 Y` returns 20 years for most of them and much less for the rates sleeve:

| ETF | first bar | ETF | first bar |
|---|---|---|---|
| SPY / QQQ / IWM / EFA / EEM | 2006-08-07 | **TLT** | **2016-02-03** |
| GLD / SLV / DBC / USO / VNQ / FXE | 2006-08-07 | **IEF** | **2017-08-04** |
| LQD 2006-08-07 · HYG 2007-04-11 | | **SHY** | **2017-08-04** |
| UUP 2007-02-20 · FXY 2007-02-13 | | | |

These ETFs have all traded since 2002-2007, so the instruments are not young. The obvious
explanation — that IB holds the prices but not the adjustment — was **tested and is wrong**: asking
the same contracts for `TRADES` instead of `ADJUSTED_LAST` returns byte-identical depth (TLT 2637
bars from 2016-02 either way; SPY 5025 from 2006-08 either way). IB simply does not serve those
years for those instruments, whatever `whatToShow` you ask for.

The failure mode is silent and specific: a cross-asset
book asking for "20 years" gets 20 years of equities and 10 of duration, and the rates sleeve
quietly contributes only the recent half of the sample — with no error, no warning, and a panel
that still looks 20 years long because the equity columns are. **Check the per-series first bar,
never the panel's.**

## Three mistakes worth not repeating

Each of these produced a confident, wrong answer before being caught:

1. **An open port is not a ready gateway, and the farm notices are not a reliable readiness
   signal.** Codes 2104/2106/2158 are emitted on a state *change*, so a gateway that has been up
   for a while hands a new client a working connection and never sends them. The first archive run
   connected successfully and then aborted with "gateway never reported a farm connection".
   `nextValidId` is the signal that actually means the API connection is live.
2. **`duration` counts back from `end`, not from the contract.** Asking `1 Y` with an empty `end`
   for a contract that expired in March 2025 returns nothing, because the window is the last year
   *from today* and does not overlap the contract at all. That was misread as IB's retention limit
   for a whole round. The tell was in the row that worked: its first bar was exactly one year
   before today.
3. **`End Date/Time ... is invalid` can be a lie.** The byte-identical end string was accepted for
   CL and rejected for ES in the same run. Use the `yyyymmdd-hh:mm:ss` UTC notation the error
   message itself recommends; the `US/Eastern` form is rejected unpredictably by this API version.

The general shape: three of the four "IB can't do this" results in round 1 were **my request being
wrong**, not IB's capability. Ruling that out before reporting a limitation is the entire
discipline here — a capability probe that does not distinguish "I asked wrong" from "it isn't
there" produces a confident inventory of things that are actually available.

## The archive

`research/ib_archive.py` writes to the gitignored cache (`QUANT_DATA_CACHE`, default
`.baseline_cache/ib`), never to git — bars are not committed, per `market_data/README.md`.

* **Tier A** — 18 cross-asset ETFs, 20 years, `ADJUSTED_LAST` total return. Its value is
  **corroboration, not new alpha**: the campaign's tradable trend measurement (Sharpe 0.590) was
  computed on a single vendor, and one vendor is a source rather than a measurement.
  `research/ib_vendor_reconcile.py` checks it — return correlation 0.996–1.000, and **12-month
  trend-signal agreement of 99.96%–100%**. The vendors disagree on individual days (mostly
  2006-2007 adjustment-policy differences) and never disagree about direction. So 0.590 is not
  vendor-fragile. That removes a doubt; it does not create an opportunity.
* **Tier B** — 17 futures markets across equity, rates, energy, metals, ags and FX, every contract
  IB still keeps. Length-poor by construction (see above), so it is archived for basis and carry
  measurement, not for a Sharpe verdict.
* **Tier FX** (`--tier fx`, 2026-08-17) — 14 IDEALPRO cash pairs, the same names as the
  `raw/histdata` tick archive, `MIDPOINT` + `BID` + `ASK`, daily and hourly. FX history on IB is
  **not** length-poor: `reqHeadTimeStamp` puts the majors at 2005-03-09, one `30 Y` daily request
  returns the whole series, and one `1 hour` request accepts a `2 Y` window (12402 bars), so a full
  hourly history is ~11 paged requests per pair per field. Measured depth (MIDPOINT; BID/ASK are
  the same dates):

  | pair | first bar | daily bars | hourly bars | pair | first bar | daily bars | hourly bars |
  |---|---|---|---|---|---|---|---|
  | EURUSD / GBPUSD / AUDUSD | 2005-03-09 | 5561 | ~133.1k | USDNOK | 2006-09-01 | 4741 | 113.6k |
  | USDJPY / USDCHF / USDCAD | 2005-03-09 | 5561 | ~133.1k | USDPLN | 2007-01-17 | 4103 | 98.3k |
  | USDMXN | 2006-06-23 | 4802 | 114.9k | NZDUSD | 2007-11-02 | 4814 | 115.0k |
  | USDSEK | 2006-09-01 | 5176 | 124.0k | USDCZK / USDHUF | 2010-05-07 | 4101 | 98.2k |
  | | | | | **USDZAR** | **2015-10-05** | **2819** | **67.5k** |

  Same lesson as the ETFs: check the per-pair first bar (USDNOK has 4741 daily bars over the same
  span in which USDSEK has 5176 — IB skips days for it), never the panel's.

  `--universe config/ib_forex_universe.csv` widens the tier to the 114 pairs IB lists as tradable
  on IDEALPRO (run one worker, phased `--whats MIDPOINT --bars both` → `--whats BID,ASK --bars 1d`
  → `--bars 1h`; IB serves big hourly pages essentially serially). The validation below ran on
  that wider set.

  **Validated 2026-08-20** (one-off e2e script, since dropped): 224 series through `audit_bars` — zero
  quality FAILs; BID<=MID<=ASK holds (worst neg-spread share 3%, on EUROMR, listed 2025). Against
  EODHD FOREX: 12m trend-sign agreement median 0.994 across 111 pairs, and every large divergence
  localizes to EODHD, not IB — triangulating each vendor against its own USD legs puts IB's
  KRWCAD 2.6 bps from its own synthesis and EODHD's 206 bps from its (EODHD's synthetic-cross /
  stale-quote weakness, already known from the fx data-plane audit). Three mainstream arms
  (SMA cross, tsmom 12-1, CSMomentum) run end-to-end through `run_experiment` on the archive:
  causality/data gates all OK, verdicts REJECT on DSR alone — the data feeds the gates cleanly;
  FX momentum stays dead. FX has no trades:
  `volume`/`barCount`/`wap` come back as `-1` and the reader (`quant.data.raw_ib`) zeroes volume.
  The archive lives on fornax at `raw/ib/forex/<PAIR>/<1d|1h>/<field>.parquet` and reads through
  `ib_forex_bars` / `ib_forex_spread`; the point of BID/ASK is the spread — the FX cost input
  neither HistData nor EODHD provides.

IB pacing is 60 historical requests per 10 minutes; the archiver deliberately sleeps 10.5s between
requests, because exceeding it returns silently truncated series rather than an error — slow and
right beats fast and subtly wrong.
