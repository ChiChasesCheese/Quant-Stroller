# 跨资产风险平价 sleeve — propshop 的 beta 底仓（SPY/TLT/GLD/DBC 月频 ERC）

**Date:** 2026-07-04   **Script:** `research/risk_parity_sleeve_e2e.py`   **Verdict:** PASS（beta 定位；不按 alpha 的 OOS Sharpe ≥ 0.5 标准验收）

实现 `docs/concepts/risk-parity-and-all-weather.md` 的两条落地路径：

1. **`erc_weights`**（`src/quant/portfolio/allocation.py`）— pod 间因果 ERC 权重，
   `rolling_sharpe_weights` 的风险平价兄弟函数。每个日期用 **截至 t−1** 的 252 日滚动协方差,
   复用 `construction.risk_parity`（**Spinu 循环坐标下降**）解出等风险贡献的 long-only 权重,
   行归一化到 1。约定与 `rolling_sharpe_weights` 完全对齐：warmup 行 NaN（无配置）、权重滞后一天、
   零方差 pod 得 0 权重（其余 pod 仍满仓归一）。TDD 六个行为测试见 `tests/test_allocation.py`
   （逆波动率退化 / 等波动等权 / 相关簇降权 / warmup / 因果性 / 零方差）。
2. **跨资产 sleeve 实测**（本 note）— 股（SPY）/长债（TLT）/黄金（GLD）/商品（DBC）的月频 ERC 组合,
   无杠杆、long-only、满仓。用的是 **完整 ERC**（非退化的逆波动率版）：协方差整体求解,
   相关的资产簇会被联合降权。只评估了 **一个配置**（252 日窗 + 月频,均为先验默认,未调参),
   `n_trials=1` 如实入账。无 vol-target 叠加（后续工作,见下）。

数据：committed baseline 的复权收盘价（DBC 为本轮用 `scripts.seed_market_data` 一次性种入,
2006-02 上市起）。共同样本 **2006-02 → 2026-06**（5129 天）,2008/2020/2022 三段危机全覆盖。
脚本完全离线跑在 committed CSV 上。

## 实测结果（脚本原样输出）

```
[universe] SPY/TLT/GLD/DBC  common sample 2006-02-06
           -> 2026-06-26 (5129 days), monthly ERC, unlevered
[book]     avg weights {'SPY': 0.263, 'TLT': 0.349, 'GLD': 0.196, 'DBC': 0.193}
           annualized one-way turnover 0.41x (rebalances are tiny)

[full sample, pre-cost]        Sharpe   CAGR    MaxDD
  risk-parity sleeve          : +0.64  +5.5%  -19.9%
  SPY buy-and-hold            : +0.53  +8.9%  -56.5%
  daily correlation to SPY    : +0.52

[crisis segments — sleeve vs SPY buy-and-hold]
  gfc_2008   : sleeve   -2.3% (MaxDD -18.5%)   SPY  -47.9% (MaxDD -56.5%)
  covid_2020 : sleeve   -3.0% (MaxDD -16.2%)   SPY   -9.7% (MaxDD -34.1%)
  hike_2022  : sleeve  -12.6% (MaxDD -19.9%)   SPY  -19.5% (MaxDD -25.4%)
```

读法（教训 #3：抗跌要实测,不许只挑有利的危机展示）：

- **2008**：风险平价的招牌场景。SPY −47.9% 的窗口里 sleeve 只 −2.3%（MaxDD −18.5% vs −56.5%）——
  长债 + 黄金扛住了股票象限的崩塌。
- **2020**：窗口（2月→4月,含 V 型反弹）内 sleeve −3.0% vs SPY −9.7%；更有意义的是深度：
  MaxDD −16.2% vs −34.1%,跌一半。
- **2022 股债双杀——已知弱点,如实呈现**：sleeve −12.6%,而且 **整个 20 年样本的最大回撤
  （−19.9%）就发生在 2022**。通胀驱动的利率暴力上行让股债同跌,重仓低波长债（平均 34.9%）
  正是伤在这里；只比 SPY（−19.5%）略好,谈不上"抗跌"。这正是概念页写明的风险平价结构性痛点,
  实测确认。
- 与 SPY 日收益相关性 **+0.52**：这是 beta 书,不是市场中性 sleeve；定位是**闲置资本的底仓**
  （容量近乎无限、年换手仅 0.41 倍单边）,不是 alpha pod。全样本 Sharpe +0.64 vs SPY +0.53,
  靠的是分散而非预测。

## 闸门记录（run_experiment, market="us.stock", n_trials=1）

`market="us.stock"` 自动计入实测中央成本档（≈2.8bps 单边）；年换手 0.41 倍 ⇒ 成本拖累约 1bp/年,
可忽略。walk-forward 折铺满样本**后半段**,所以 gated OOS 窗 ≈ 2016-04 → 2026-06——2008 不在
OOS 窗内（报告里 gfc_2008 为 "—"）,该段以上面的全样本分解为准。

```
  Verdict         PASS
  OOS Sharpe      0.77   (Sortino 1.01, Calmar 0.35, CAGR 6.94%, MaxDD -19.89%)
----------------------------------------------------------------
  GATES
----------------------------------------------------------------
  data_quality           OK    no impossible returns
  truncation_invariance  OK    no lookahead
  trade_mode             OK    long_only, supported
  deflated_sharpe        OK    Sharpe 0.77, P(real|1 trials)=0.97 (need 0.95)
  crowding               OK    0 prior 'risk_parity'
```

诚实说明：任务预期"beta 拿到 DSR REJECT 属正常",实际 **DSR 以 0.97 通过**（单一配置、
后半段 OOS 恰好覆盖 2016→2026 的多资产牛市 + 2022 回撤修复）。这不改变定位——PASS 说的是
"这条收益流在统计上不是挑出来的运气",不是"这是 alpha"。它的收益来源是资产类别风险溢价,
相关性 +0.52 也说明它不满足 alpha pod 的低相关要求；验收依据仍是危机段实测 + 相关性 + 闸门记录。

## 后续（已在 BACKLOG 框架内,不在本轮范围）

- **vol-target 叠加**：`construction.vol_target` 可直接复用,把 sleeve 波动率拉到目标水平
  （经典风险平价要加杠杆才到股票级波动;无杠杆版天然低波、CAGR 偏低）。
- **接入 `allocate()`**：`erc_weights` 已是 `rolling_sharpe_weights` 的同形兄弟,
  在 pod book 里作为可选权重方案接入是独立的小改动。
- 2022 型 regime 的对策不在"调风险平价"里,在宏观层（VRP>0 降险 overlay,见
  `research/macro_indicators.md`）与危机凸性 sleeve 的组合上。
