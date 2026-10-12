## 2026-10-12 · 净敞口 book 的 carry 按腿的资产类别记,口径落进 ledger(qs-kuuy.9,#730)

- **新增**:`quant.core.financing.CarryConvention` + `financing_charge(carry=...)` /
  `run_experiment(carry=...)` —— 每条腿按自己的类别记 carry:股票价格指数付融资、收股息;
  全收益指数付融资;商品**现货**指数付融资、收 `TR − spot`(抵押 + 展期);超额收益序列两样都不记;
  汇率现货不付融资、只记利差。按日历时间(ACT/365.25)计息,不按每根 bar `1/ppy`。
  `carry=None` 与旧的「单一利率 × 净敞口」逐字节一致(#730)。
- **新增**:`quant.data.index_carry` —— INDX 各腿的信用从哪来(TR 兄弟对逐 bar、国别 ETF 分红率下界、
  宏观库 `SR_<ccy>` 利差);缺数据记零并报覆盖率,不插补。`short_rate_series(splice=...)`:UST3M
  起点(1990-01-09)之前用 `INDX/IRX`,而不是 4% 兜底(#730)。
- **变更**:ledger 行新增 `carry_convention` / `carry_credit_ann` / `carry_legs`(每腿类别、是否融资、
  均值权重、信用覆盖率、来源的 JSON),净数可从行里复导。`research/deep_macro_trend_e2e.py` 以**同一个**
  exp_id 在新口径下重判(0 个新 trial)(#730)。
