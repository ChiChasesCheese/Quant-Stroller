# Macro vintage audit — is the overlay's verdict polluted by revisions? (2026-07-13)

ALFRED (ArchivaL FRED) snapshots every published vintage of a series, so we can
compare **what a 2008 strategy actually saw** (vintage `2008-09-05`, the Friday
before Lehman) against **today's revised history** (`2026-07-13`) and ask: would
`macro_risk_state` — the decision input behind `MacroRegimeOverlay` /
`MacroVolTarget` and the studies in `research/macro_indicators.md` — have read
differently in real time?

Access: `load_macro(..., vintage="2008-09-05")` (opt-in, keyless
`alfredgraph.csv`; catalog `fred=` field maps canonical ids). Script:
`research/macro_vintage_audit.py`.

## The number: 0 flag flips

`macro_risk_state` reads three inputs: term spread (UST10Y − UST3M), VIX, and
the HYG/LQD credit proxy. Revision exposure, 1990-01→2008-09 overlap:

| input | source of revision risk | mean abs revision | max | % obs revised | overlay flag flips |
|---|---|---|---|---|---|
| UST10Y (DGS10) | FRED restatement | 0.000004 pp | 0.02 pp | 0.02% | — |
| UST3M (DTB3) | FRED restatement | 0.0001 pp | 0.03 pp | 0.7% | — |
| term spread < 0 (inverted-curve sub-signal) | ← both legs | | | | **0 / 4673 days** |
| VIX | none in practice — exchange-published; repo reads CBOE/EODHD, not FRED (ALFRED has no 2008 VIXCLS vintage, HTTP 404) | ~0 | | | 0 |
| credit proxy (HYG/LQD) | none — traded ETF total-return prices, never restated | 0 | | | 0 |

Treasury constant-maturity yields see only rare 2–3 bp corrections; over 4,673
overlapping days **not one** inverted-curve flag differs between the 2008
vintage and today's series. VIX and the credit ETF legs are market prints, not
statistical estimates — they have no revision channel at all.

**Conclusion: the existing macro overlay's verdicts (vol-law consistency, VRP
timing, MacroVolTarget beating reactive sizing) are NOT polluted by revision
lookahead.** Its inputs are market-observed; today's files equal the vintage
files to numerical noise.

## The counterfactual: revised aggregates are a different animal

The backlog's growth-regime axis (GDP / unemployment / PMI via
`EODHDIndicatorSource`) would consume *statistical* series. UNRATE, same
comparison (2008-09-05 vintage vs today, monthly 1990→2008):

| | mean abs revision | max | % months revised | Sahm-style rule flips (2000→2008-08) |
|---|---|---|---|---|
| UNRATE | 0.006 pp | **0.1 pp** | 6.3% | 1 / 104 months (1.0%) |

Headline unemployment is revised (seasonal-factor + benchmark passes), and a
trailing-min threshold rule ("UNRATE > 12m min + 0.3") flips on ~1% of months in
this window. Small — but nonzero, and this window is friendly (revisions
concentrate at cycle turns, exactly when the rule matters; GDP revisions are an
order of magnitude larger than UNRATE's). Any future signal on revised
aggregates must be built on `vintage=` loads, not the default files.

## Operational rules

1. **Market series (yields, VIX, ETF/index prices): default `load_macro` files
   are PIT-safe** — measured, not assumed.
2. **Revised aggregates (UNRATE, GDP, PMI): only `load_macro(...,
   vintage=...)` counts as PIT**; the contract
   `config/data_contracts/macro_vintage.yaml` records the semantics, and
   `UNRATE` is in the catalog flagged accordingly.
3. Systematic vintage *enumeration* (a full real-time panel: each observation
   at its own first release) needs a free `FRED_API_KEY` (`fred/release/dates`)
   — not in `.env` yet; the keyless `alfredgraph.csv` path used here covers
   named-date sampling. Upgrade path documented in
   `quant/data/macro/sources/alfred_src.py`.
