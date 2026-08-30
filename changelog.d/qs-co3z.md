## 2026-08-20 · 美股基本面块:同一套东西在美股是另一个结果(qs-co3z,#706)

- **新增**:`quant.alpha.fundamental_us` + `fundamental_us_specs` —— **71 个美股基本面因子、
  9 个 cluster**,与 A 股 73 因子/9 cluster 逐维度对应。两市场共用同一个
  `FundamentalPanels`(原 `CnFundamentalPanels`,本就市场无关,已改名并保留别名),
  所以 **CN-US 差异是市场差异,不是两套管线的差异**。数据源 SEC EDGAR FSDS
  (2824 万条记录 / 16000 ticker / 2011-12..2026-01)。(#706)
- **变更**:`quant.data.fundamentals.bulk.CONCEPT_TAGS` **9 → 40 个概念 / 73 个 tag 别名**,
  补齐资产负债表、利润表、现金流量表。7 个测试钉的是**别名机制**而非算术 —— 这层真正会坏的
  是别名漂移(ASC 606 把营收挪到 `RevenueFromContractWithCustomer*`、cost of sales 在 filer
  间分裂、长期债务三种写法):优先序即偏好序、一个 tag 只属一个概念、自定义扩展 tag
  (`version == adsh`)必须拒绝、一个 filing 报多别名时最优先者胜。(#706)
- **修复**:三个我自己的实现缺陷,都是跑起来才暴露的。①TTM builder 原写成
  concept×month×ticker 三重循环(真实面板上约 1500 万次 pandas 过滤,跑不完),
  且它实际只取「最新年度 fact」——那正是 `merge_asof` 一步的事,已向量化;
  「去年同期」从二次搜索改为 `shift(12)`,这是 PIT 的正确定义(YoY 分母应是**一年前能看见
  的数**)。②市值覆盖率只有 53.9%(`CommonStockSharesOutstanding` 仅 12.7k/16k filer 报,
  而市值是整个 Value cluster 的分母),`share_count` 改为跨四个股本概念 coalesce → 62.3%。
  ③最终拼装时 MultiIndex 重复(EDGAR 的 ticker 映射不是单射,多个 CIK 会共用符号),
  在 stack 接缝处显式去重。(#706)
- **修复(数据质量,决定所有数字可不可信)**:第一版结果里**所有臂的超额 SR 精确等于 −0.27**
  (26 行),而绝对 Sharpe 明显不同 —— 不可能是真的。根因是等权市场月收益 **std 331%、
  年化 51.2%**,由仙股/OTC 价格错误主导(`NXTT 2022-06 +109544x` 反向拆股被当成收益、
  `DCTH +450x`、`CDIX +332x`)。**问题在宇宙不在统计**:A 股只剔最小 30% 市值就够,
  美股必须加机构可投资筛(`price >= $5` + 日均成交额 `>= $1M`),并按 `data_quality_gate`
  同一条线(|return| > 100%)截断残余故障。筛后 forward return std 从 331% 降到 **13.0%**,
  样本 347k → 267k。(#706)
- **结论**:**基本面在美股能自己站住,在 A 股不能**。单因子 |t|>2 美股 48/71 vs A 股 27/73;
  差距最大的正是 A 股上近乎死掉的 Quality(0.85→3.30)、LowLeverage(0.58→3.15)、
  DebtIssuance(0.53→3.45)。仅 Accruals(1.90 vs 1.04)与 ProfitGrowth(1.94 vs 1.60)
  A 股更强,而 A 股 Accruals 靠的是本轮新增的增速差构造 —— **盈余操纵信号在 A 股更值钱**。
  交互结论亦反转:A 股两种形式都成立(+54%),美股仅条件化的 C2 成立(+9%),混合式 C1 反而
  低于价量基线。**最该看的不是绝对 Sharpe**:价量臂 0.67 但超额 SR −0.02、换手 13x
  (赚的是市场本身),基本面臂 0.65 但超额 **+0.51**、换手仅 4x —— 只看绝对值会得出错误的
  部署判断。详见 `research/fundamental_us.md`。(#706)
