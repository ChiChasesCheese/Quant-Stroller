# Market structure ratios → macro store (qs-hcm) — design

_2026-07-20. Status: implementing. Ticket: `qs-hcm`._

## Goal

Land **monthly market-structure ratios** (derivatives vs spot activity) as
canonical macro series for regime features. Extreme z-score drift is a
**research trigger** for `structure_window` investigation — not an automatic
trade signal.

Narrative anchor: `research/video_scout/layers/data-layer.md` §4
(Jane Street India case → need turnover-structure data, not prices).

## Non-goals

- No India/NSE data or execution path.
- No paid CME DataMine / OPRA feeds.
- No strategy e2e / promote in this ticket (eng data plane only).
- Do not revive `research/backlog/*.md` checkbox tickets.

## Seam

Extend the existing **macro** stack only:

`MacroSource` → `MacroStore` → `load_macro` / `macro_panel`.

No new ABC. New vendor adapters under `quant.data.macro.sources/` plus pure
parsers/features in `quant.data.macro.structure`.

## Catalog ids

| id | freq | meaning | vendor |
| --- | --- | --- | --- |
| `PCR_TOTAL` | daily | CBOE total put/call | CBOE `totalpc.csv` |
| `CBOE_OPT_VOL` | daily | CBOE total options contracts | CBOE `totalpc.csv` |
| `CME_ES_VOL` | daily | CME E-mini S&P volume | CME volume CSV (fixture / optional live) |
| `US_DERIV_SPOT_VOL_RATIO` | monthly | (CBOE opt + CME ES) / SPY share volume | derived |
| `CRYPTO_PERP_SPOT_VOL_RATIO` | monthly | OKX BTC swap quote vol / spot quote vol | OKX candles `1M` |

`MacroSeries.structure` tags which adapter owns the id (same pattern as
`cboe` / `deribit` stems).

## Causality / PIT

- CBOE daily stats: use calendar date of the file (same-day close print; research
  should still `shift(1)` before trading decisions via existing macro PIT helpers).
- OKX monthly candle: bar open time is the month start; ratio is known after the
  month closes — store on month-end UTC.
- Extreme-drift helper is strictly causal trailing z (no centered window).

## Live vs hermetic

- All parsers accept `str` / `bytes` / `list` fixtures — zero network in tests.
- Live HTTP behind adapters; non-200 / block (CME anti-bot) **degrades to empty**,
  never raises (mirror `CBOEIndexSource`).

## File domain

- `src/quant/data/macro/structure.py`
- `src/quant/data/macro/sources/{cboe_volume,cme_volume,okx_structure,structure_ratio}_src.py`
- `src/quant/data/macro/catalog.py`, `ingest.py`
- `tests/macro/test_macro_structure*.py`
- `docs/changelog.md` (+ this design)
