## 2026-10-19 · Treasury auction event table + DGS2/DGS5 into the raw zone (qs-2ytu.27, #776)

- **New**: `quant.data.raw_carry.treasury_auctions()` reads
  `raw/fiscaldata/auctions_query_notes_bonds.csv` (Fiscal Data `auctions_query`, all note/bond
  auctions from 1979: announcement date / auction date / issue date / term / issue size) and returns
  a typed event table sorted by auction date; offline it returns an empty table; a single-page
  archive that fills the API page limit is judged truncated and refused.
- **New**: `scripts/carry_raw_archive.py` adds `fred/DGS2.csv`, `fred/DGS5.csv` and the
  `fiscaldata/` vendor (vendor as-is, append-only, sha256 in the manifest). This is the data
  foundation of podAO (Treasury supply calendar, `ust_supply_calendar`); research conclusions in
  `research/pods/podAO_ust_supply_calendar/`.
