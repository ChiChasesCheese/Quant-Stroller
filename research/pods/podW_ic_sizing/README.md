# pod W — IC 基差 sleeve 在 <$0.5M 的仓位颗粒度:剩余名义放中证500 ETF(510500),重跑 book_e2e

票 `qs-2ytu.11`(fleet epic `qs-2ytu`,discovered-from `qs-2ytu.4`)。family **`cn_index_futures_basis`**
(继承 podR,#734 研究 PASS + #736 执行 PASS ⇒ confirmed)。**执行测量,0 个 alpha trial**:计费仍为 2。

> **本文件是预注册,在任何真实数据跑之前提交。** 跑完后只追加「结果」一节,不改上面的臂、闸和计费。

## 问题

#736:CNY 3.5M(≈$0.49M)只能持 2–3 手 IC(一手 ≈ CNY 1.0–1.3M),OOS 平均只部署 82% 名义(最低 60%),
OOS gap **−107 bps/年 = 整手颗粒度 −104 + 撮合保真 −2.6**。剩下 ~18% 现金在引擎里不计息。
本票问:把这部分剩余名义放进 **中证500 ETF**,缺口能收回多少、组合跟「纯向量目标」的跟踪误差是多少?

## 机制(谁付钱 —— 这里没有新 alpha)

颗粒度丢掉的是剩余名义上的 **两样东西**:(a) 中证500 的 beta,(b) 期货贴水带来的**基差超额**。
ETF 只能补 (a):它跟踪的是现货全收益,拿不到期货贴水。所以**事前预期**(写在跑之前,可证伪):

- 跟踪误差会大幅下降(残差腿的 beta 被对冲掉,只剩基差噪声);
- 平均 gap **不会**收窄到 0 附近:剩余 ~18% 名义上仍放弃 ~6%/年 的基差(+ ETF 费用/跟踪成本),
  粗估仍约 −100 bps/年量级。若真如此,判决就是「颗粒度缺口在 <$0.5M 不可经由 ETF 收回」——这同样是交付物。

## 预注册设计

### 不变的部分(import,不重写)

- 权重 = #734/#736 的 `ic_rolldown` 换月规则:`podR_ic_basis/exec_e2e.build_weights`(= `eval.make_signal` on
  `eval.build_bundle`),由 podR 的 `--dump` 在 fornax 生成同一份 `weights.parquet` / `bars.parquet`。
- 期货腿:`cn.futures` yaml(乘数 200、一手 = 200 指数单位、0.5 bps/边、±10%),整手,不缩乘数。

### 剩余名义工具(residual instrument)

- **510500.XSHG(南方中证500ETF)走 `cn.stock` 市场规则**:100 份一手、2.5 bps/边佣金、不可做空、T+1、±10%。
  **印花税 = 0**:ETF 二级市场交易免印花税(引擎本来也不收 `stamp_tax_bps`,对 ETF 恰好正确)。
  **最低佣金 CNY 5**:`BookNautilusEngine` 还不收 cn.stock `min_fee`(qs-qhxw),**事后**按每笔
  `max(0, 5 − 名义 × 2.5bps)` 补扣,从 e2e 净值里减掉后重算 CAGR,并单独报占比。
- 数据:仓内 `cn.stock` 源(jqdata)**没有 ETF**;510500 只在 fornax 的 EODHD 档案
  (`eodhd/eod/SHG/510500.parquet`,opt-in 厂商,不是默认源 —— 这里是显式选择,不是静默回落)。
  用 `adjusted_close`(拆分 + 分红调整 ⇒ ETF 自身的**全收益**,已含管理/托管费与跟踪误差),
  OHLC 按 `adjusted_close/close` 同比缩放,成交量反向缩放(成交额不变)。**不是 TR 代理**:用真实 ETF。
- 已知数据缺陷(跑之前已发现):2022-08-26 一根坏 bar(+14.3%,超 ±10% 涨跌停,当日中证500 实际下跌,次日回落)
  → 该日用前一日调整收盘价替换(平),并写进结果的 `data_fixes`。2015-04-15 的 3:1 份额合并在窗口(2015-04-16 起)之前。
  一手按调整价计(窗口内调整价 ≤ 原始价,一手 ≈ CNY 500–800),对 CNY 3.5M 的颗粒度影响可忽略,照样报 `lot_truncated_notional`。

### 剩余名义再平衡规则(唯一配置,不扫参)

- **只在 IC 权重变化的那一天(= 换月 / 首次建仓)再平衡**,其余日子两条腿都漂移不交易。
- 当日 ETF 目标权重 `w_etf = max(0, Σw_IC − n·200·F/NAV)`,`n = floor(NAV·Σw_IC / (200·F))` = 引擎在同一 bar
  会买的手数。`NAV` 由一个**确定性预推**(按收盘价、同样的费率、同样的整手规则)逐日推出 —— 权重面板必须事先给定,
  所以剩余比例只能这样预算。**有效性检查**:引擎实际持有手数与预推手数逐个换月日对比,不一致次数必须报告。
- 现金收益:**0**(引擎里期货全额资金、闲置现金不计息,向量目标也不计现金收益,两边一致)。研究闸的超额序列已在
  `(1−m)` 上计入 SHIBOR 3M;本票不再给剩余现金加货币基金收益 —— 只在结果里给一个**标明为估算**的量级。

### 比较基准

- **纯向量目标** = #736 的向量书:100% 名义滚动 IC(价格收益、全额资金、0.5 bps)。`gap_mixed = e2e(混合书) − 向量(纯 IC)`,
  bps/年。注意 `book_e2e_check` 自己报的 gap 对比的是**混合面板**的向量版(IC 1.0 + ETF 剩余,总敞口 > 1),那是内部
  一致性诊断,**不是**判据。
- 跟踪误差 `TE = std(r_e2e,t − r_vec,t) × √243`,日频,同一 OOS 窗口。对照:#736 的纯期货 e2e 的 TE。

### 资金 / 窗口

- **headline CNY 3.5M**;CNY 500k(< 1 手 ⇒ 混合书 = 100% ETF,如实报告);窗口 = 全样本 2015-04 → 2026-07
  与 OOS 2020-12-02 → 2026-07(研究闸打分区间)。「之前」= 同一引擎、同一数据的纯期货书(复现 #736)。

### 通过标准(headline CNY 3.5M,OOS;全部满足 ⇒ PASS)

| # | 闸 | 阈值 |
| --- | --- | --- |
| W1 | OOS `\|gap_mixed\|`(扣 ETF 费用、跟踪成本、事后最低佣金) | ≤ 30 bps/年 |
| W2 | OOS TE(混合 e2e vs 纯向量目标) | ≤ 1.0%/年 |
| W3 | 有效性:始终 ≥ 1 手、ETF 从不为负、预推手数与引擎手数不一致次数 = 0 | 全满足,否则测量作废 |

报告项(不进判决):全样本同口径、CNY 500k、成交笔数(分腿)、佣金(分腿,CNY 与 bps/年)、最低佣金补扣占比、
ETF 相对中证500 价格指数的年化跟踪差、gap 拆解(颗粒度 / 撮合 / ETF 成本)。

### 计费

0 个新 alpha trial:权重、合约、换月规则全部继承;ETF 剩余腿只由**整手取整残差**决定,不由任何信号决定。
任何按信号改变持仓的臂(本票**没有**)都要计入 `cn_index_futures_basis`(k=2 → 3)。

## 跑法

```bash
# fornax:podR 的输入 dump(与 #736 同一函数)
PYTHONPATH=src python research/pods/podR_ic_basis/exec_e2e.py --dump
# 本地:把 weights/bars + EODHD 510500 拷到 research/pods/podW_ic_sizing/exec_inputs/ 后
uv run python research/pods/podW_ic_sizing/exec_mixed.py
uv run python research/pods/podW_ic_sizing/exec_mixed.py --synthetic   # 离线冒烟
```
