## 2026-10-19 · Treasury auction table gains coupon and vendor-anchor fields (qs-2ytu.29, #778)

- **Change**: `quant.data.raw_carry.treasury_auctions()` gains the optional columns `int_rate`
  (coupon rate, %) and `first_int_payment_date`, plus two vendor anchors: `currently_outstanding`
  (outstanding amount of that CUSIP before the reopening) and `est_pub_held_mat_by_type_amt`
  (public holdings maturing on the issue date). If an archive lacks these columns it returns all
  missing values rather than raising. podAQ (month-end coupon + maturing-principal reinvestment
  dose, the 3rd trial of `ust_supply_calendar`) uses them to rebuild the Treasury cash-flow schedule
  point-in-time; research conclusions in `research/pods/podAQ_ust_monthend_reinvest/`.
