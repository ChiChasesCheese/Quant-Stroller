## 2026-10-12 · Carry of net-exposure books is booked per leg asset class, convention recorded in the ledger (qs-kuuy.9, #730)

- **New**: `quant.core.financing.CarryConvention` + `financing_charge(carry=...)` /
  `run_experiment(carry=...)`: each leg books carry by its own class. Equity price indices pay
  financing and receive dividends; total-return indices pay financing; commodity **spot** indices pay
  financing and receive `TR - spot` (collateral + roll); excess-return series book neither; FX spot
  pays no financing and books only the rate differential. Interest accrues in calendar time
  (ACT/365.25), not `1/ppy` per bar. `carry=None` is byte-for-byte identical to the old "single rate
  x net exposure" (#730).
- **New**: `quant.data.index_carry`: where the credit for each INDX leg comes from (per-bar from the
  TR sibling pair, a lower bound from country-ETF dividend rates, the `SR_<ccy>` spread in the macro
  store); missing data is booked as zero and coverage is reported, with no imputation.
  `short_rate_series(splice=...)`: before the UST3M start (1990-01-09) it uses `INDX/IRX` instead of
  a 4% fallback (#730).
- **Change**: ledger rows gain `carry_convention` / `carry_credit_ann` / `carry_legs` (JSON of each
  leg's class, whether financed, average weight, credit coverage, source), so the net figure can be
  re-derived from the row. `research/deep_macro_trend_e2e.py` is re-judged under the new convention
  with the **same** exp_id (0 new trials) (#730).
