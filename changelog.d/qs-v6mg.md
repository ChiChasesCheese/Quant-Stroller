## 2026-08-18 · A股基本面因子源进 catalog:填补「2271 个因子全是价量」的空白(qs-v6mg / qs-2ry9,#703)

- **新增**:`quant.alpha.fundamental_cn` + `fundamental_cn_specs` —— **73 个 A 股基本面因子、
  9 个会计维度**(Value 13 / Quality 10 / Profitability 9 / Investment 9 / ProfitGrowth 7 /
  LowLeverage 7 / DebtIssuance 7 / Accruals 6 / Size 4),接进 `catalog.build_entries()`,
  origin=`fundamental_cn`,是 catalog 九个 origin 之外**第一个非价量源**。family 按 cluster
  分而非一个大桶 —— 同一 family 会让未来每次基本面实验继承整块 trial 历史,正是 `tabat_cn`
  从 154 累到 2310 的那个效应。(#703)
- **新增**:`CnFundamentalPanels` 一次性吃掉全部 PIT 复杂度(pubDate asof 而非 statDate、
  年初至今累计转单季、TTM min_periods=4、550 天陈旧剔除),73 个因子体因此退化成一行比值。
  PIT 是唯一能悄悄毁掉研究的环节,所以它只存在于一个有测试的地方。12 个测试各钉一种真实
  错法:用未发布的数字 / 把累计当单季 / 三季度冒充 TTM / 跨缺口做差 / 死公司永远沿用最后
  一份报表 / 重述改写历史。(#703)
- **新增**:`cn_ashare` 补三个数据轴 `fin_income` / `fin_balance` / `fin_cashflow`。(#703)
- **实测(fornax 真实 jqdata,181 月 × 4933 codes)**:73/73 算出、0 skipped、覆盖率多数
  >99%;|t|>2 的 27/73。最强两个是本次新增的「增速差」构造 —— `inv_gr_sale`(存货增速−营收
  增速,t=**−5.74**)与 `ar_gr_sale`(应收增速−营收增速,t=**−5.54**),压货与虚增收入的经典
  检测,把 Accruals 维度的 |t| 中位从 1.01 提到 1.90。**归档的真正理由是正交性**:跨组
  (基本面×价量)|ρ| 中位 **0.038** vs 基本面组内 0.097。(#703)
- **裁决(qs-2ry9,REJECT)**:设计跑前写死在票上、事后未改(全量不做 IC 预筛、等权、
  grid=1、不做个股空头)。charge=**1**,n=181 月时 DSR 门槛 benchmark_SR 仅 **0.134**,
  而 45bps 下 Sharpe 只有 +0.08、dsr_prob 0.54 —— 连这个极低门槛都够不着。
  **qs-ijga 那条铁律的第三次验证:记账修正不造 alpha。** 这批因子的价值在组合构建
  (风险暴露维度、其他 sleeve 的中性化、与价量联合建模的输入),不在自己单独跑 sleeve。(#703)
- **修复(自查,如实记录)**:第一版合成器直接平均 raw rank、**未对齐因子方向**,而这个块
  混着经济符号相反的因子(`ebit_ev` IC +0.036 vs `inv_gr_sale` −0.018),等权让它们抵消、
  多数符号决定整本书方向 → 负 Sharpe。那是坏的合成器而非关于因子的证据。PIT expanding IC
  定向值 +0.12 Sharpe,IC 加权再值 +0.12;两步都用因果 expanding IC、无可调超参,charge 仍为 1。(#703)
