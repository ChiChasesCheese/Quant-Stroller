## 2026-10-19 · Treasury 拍卖表补齐票息与 vendor 锚字段(qs-2ytu.29,#778)

- **变更**:`quant.data.raw_carry.treasury_auctions()` 新增可选列 `int_rate`(票面利率,%)、
  `first_int_payment_date`,以及两个 vendor 锚 `currently_outstanding`(续发前该 CUSIP 的存量)、
  `est_pub_held_mat_by_type_amt`(发行日到期的公众持有量)。存档缺这些列时返回全缺失,不报错。
  podAQ(月末票息 + 到期本金再投资剂量,`ust_supply_calendar` 第 3 次试验)用它按 PIT 重建
  国债现金流日程;研究结论见 `research/pods/podAQ_ust_monthend_reinvest/`。
