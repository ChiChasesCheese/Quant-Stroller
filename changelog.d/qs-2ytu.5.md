## 2026-10-13 · FRED DGS10 reader + constant-maturity Treasury total return (qs-2ytu.5, #743)

- **New**: `quant.data.raw_carry.fred_daily` (reads any FRED daily series from raw/fred, drops `.`
  missing values rather than filling zeros) and `par_bond_price` / `cmt_total_return` (rebuilds the
  daily total return of a constant-duration Treasury from the 10-year CMT yield: bought at par the
  previous day, repriced at the new yield the next day, plus ACT/365.25 accrued coupon).
  `scripts/carry_raw_archive.py` gains the `fred/DGS10.csv` archive source. It serves the bond leg of
  the podZ pension month-end rebalancing research (`research/pods/podZ_pension_rebal/`), #743.
