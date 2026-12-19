## 2026-10-12 · Long-history carry inputs into raw: FRED DTB3 / French country dividends / Shiller S&P D/P (qs-2ytu.7, #738)

- **New**: `quant.data.raw_carry`: three new raw vendor partitions (`raw/fred/`, `raw/french/`,
  `raw/shiller/`, archived as-is by `scripts/carry_raw_archive.py`, append-only, sha256 in
  `manifest.jsonl`). `dtb3_short_rate` by default converts the **discount** yield of DTB3 to the
  bond-equivalent yield on the same basis as UST3M (measured on the 1990-2026 overlap,
  `UST3M - BEY(DTB3)` = -1.4bp, whereas `UST3M - DTB3` = +5.5bp and grows with the rate level);
  `french_country_dividend_credit` = monthly "with dividends minus without dividends" return of
  French's local-currency country market portfolios; `shiller_dividend_yield` = S&P Composite
  `D / P`. All NaN offline, no imputation (#738).
- **New**: `LegSpec.history` + `indx_carry_convention(history=True)`: fills in declared order only
  on days the primary source did not measure (GSPC <- Shiller; N225 <- French Japan; HSI <-
  `INDX/HSIDV` (Hang Seng total return) -> French HK; AORD <- French Australia; AEX <- French
  Netherlands), **never overwriting** a measured value, and `source` records how much each filled.
  `history=False` is the qs-kuuy.9 convention, unchanged (#738).
