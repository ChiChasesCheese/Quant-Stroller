# pod X — IC 基差 sleeve 按「可部署的书」重判执行闸:IC 整手 + 510500 剩余,干净全窗 ETF 历史 + book_e2e 区间年化修复

票 `qs-2ytu.12`(fleet epic `qs-2ytu`,follow-up of `qs-2ytu.4` / `qs-2ytu.11`)。family **`cn_index_futures_basis`**
(#734 研究 PASS,DSR p 0.997 @k=2)。**执行测量,0 个 alpha trial**:计费仍为 2。

> **本文件是预注册,在任何真实数据跑之前提交。** 跑完后只追加「结果」一节,不改上面的书、闸和计费。

## 为什么要重判

- #736 报的 OOS E2 gap −107 bps/年是**测量缺陷**:OOS 切片的权重配全历史 bars 传给 `book_e2e_check`,
  `compute_metrics` 按 `len(equity)` 年化,前 1373 根空仓平线把 gap 稀释了约一半。裁窗后 = **−224.7**
  (> 预注册 E2 的 200)⇒ PM tick 4 撤回 qs-2ytu.4 的 confirmed。
- 那本书(纯期货,~13% 剩余现金闲置)也不是真实账户会持有的书。podW(#739)的混合书(IC 整手 + 510500 剩余)
  OOS gap −92.8、TE 0.68%,但它的全样本数字因 EODHD 510500 的 2019-04-29 → 05-06 ~5 倍错位而无效,E1 无法判。

本 pod 做三件事:(1) 按 ADR-0012 先写红探针再修 `book_e2e_check` 的年化区间契约(bug **qs-6ig8**);
(2) 换一条干净的 510500 全窗历史;(3) 用 **#736 原封不动的 E1/E2/E3** 判这本可部署的书。

## 1. 契约修复(qs-6ig8,已在本 PR 落地,先于任何真实跑)

`book_e2e_check` 现在只在**权重面板自己的索引区间** `[weights.index.min, weights.index.max]` 上度量:区间外的 bars
在向量 / 事件两条路径之前就被裁掉,实际区间写在 `BookE2E.span`。设计选择:按面板索引裁,而不是按「第一个非零权重」裁
—— 一个**自己选择空仓**的策略(warm-up、择时)在它自己的索引里照样付出那段时间;只有调用方切片造成的、面板之外的历史才被排除。
覆盖全部 bars 的面板(常规用法)数字逐位不变;默认 `str` market API 不变。探针 `tests/probes/test_qs_6ig8.py`
(红 → 修 → 回归守卫),单测 `tests/experiment/test_book_e2e.py::TestMeasurementSpan`。

## 2. 剩余名义工具:510500 的干净全窗历史

- **源 = jqdata(fornax `~/dataset/cn_stock/fund_nav/nav_<yyyy>.parquet`,经 `cn_root()` 读),`510500.XSHG`
  的每日单位净值 `unit_net_value` 与累计净值 `acc_net_value`**(2013-03-15 → 2026-07-31,3251 行)。
  jqdata 的 `daily/price` **没有 ETF 行情**,所以没有可用的 jqdata 成交价序列;净值是交易所/基金公司公布的官方值,
  是这只 ETF 本身(含管理费、托管费、跟踪误差)的价值,不是指数代理。
- **全收益构造(唯一规则,不扫参)**:日收益 `r_t = u_t/u_{t-1} − 1`;在**公司行为日**(`|Δacc/acc − Δu/u| > 30 bps`,
  即累计净值与单位净值的日收益背离:份额拆分/合并、分红除息)改用累计净值的日收益 `a_t/a_{t-1} − 1`(累计净值把分红加回、
  对拆分连续)。TR 水平按最后一日的单位净值锚定(后复权,同 EODHD `adjusted_close` 的口径)。
  预期的公司行为日(跑之前已从数据里看到):2015-04-14 份额合并(窗口外)、2022-08-26 份额拆分、
  2024-05-17 / 2025-01-16 / 2026-01-16 / 2026-07-15 四次分红。**交叉核对**(只报告):检出日与 EODHD `actions`
  的拆分/分红日期、金额一致性;EODHD 收盘价 / jqdata 单位净值 = 折溢价(把 EODHD 的 2019 错位和 2022-08-26 拆分错日定位到 EODHD 一侧)。
- **bars**:`open = high = low = close = TR`(净值是日终一个数;引擎在 bar 收盘成交)。成交量取常数 1e8 份 —— 510500
  日成交额(CNY 1–50 亿)比最大的剩余单(< CNY 1.1M)大两个数量级以上,流动性不约束;**不模拟盘口深度**。
- **已知局限(跑之前写下)**:按净值成交 = 忽略二级市场折溢价(中位数 −0.05%,2015 股灾期个别日 ±2–7%)。ETF 只在
  IC 再平衡日(~5 次/年)交易,所以折溢价只在这些日子进入,量级远小于 200 bps 阈值;但 2015 的数字可能略乐观。
- **审计**:`audit_bars(bars, Symbol cn.stock.510500, source="jqdata.fund_nav")` 不得 FAIL;窗口内与 IC bars
  交易日对齐(缺失日数报告);TR 相对中证500 价格指数(jqdata `000905.XSHG`)逐年超额(≈ 股息率 − 费用)与日相关作为合理性收据。
  审计 FAIL ⇒ 测量作废(不判 E1/E2)。

## 3. 被判的书(全部继承,不改)

- **IC 腿**:#734/#736 的 `ic_rolldown` 权重(`podR_ic_basis/exec_e2e.build_weights`,podR `--dump` 生成同一份
  `weights.parquet` / `bars.parquet`),`cn.futures`(乘数 200、一手 = 200 指数单位、0.5 bps/边、±10%),**整手向下取整**(podR 规则)。
- **ETF 剩余腿**:podW 的规则原样 import(`podW_ic_sizing/exec_mixed.residual_panel` / `measure`):只在 IC 权重变化日
  再平衡,`w_etf = max(0, Σw_IC − n·200·F/NAV)`,`n` 由确定性预推算出;`cn.stock` 规则(100 份一手、2.5 bps/边、
  不可做空、T+1、±10%),印花税 0(ETF 免征)。
- **CNY 5 最低佣金**:`BookNautilusEngine` 还不收 `min_fee`(**qs-qhxw 未修**),按 podW 的做法每笔 ETF 成交**事后**补扣
  `max(0, 5 − 名义 × 2.5bps)`,从 e2e 净值里减掉后重算 CAGR。
- **现金收益 0**(两边一致,同 podR/podW)。
- **向量目标 = 纯 100% 名义滚动 IC**(podW 定义:价格收益、全额资金、0.5 bps)。`gap = e2e(混合书,扣最低佣金) − 向量(纯 IC)`,bps/年。
  `book_e2e_check` 自己对混合面板报的 gap(总敞口 > 1 的混合向量书)只是内部诊断,**不是**判据。
- **明确不在范围内**:任何改变持仓的臂(整手四舍五入、杠杆、选合约)—— 那要计入 `cn_index_futures_basis`(k=2→3),本 pod 没有。

## 4. 通过标准(= #736 预注册原文,阈值不改)

| # | 闸 | 阈值 |
| --- | --- | --- |
| E1 | headline CNY 3.5M,全样本 2015-04 → 2026-07,`\|gap\|` | ≤ 200 bps/年(`book_e2e_check` 默认阈值) |
| E2 | headline CNY 3.5M,OOS 2020-12-02 → 2026-07(研究闸打分区间;bars 由修好的闸按面板区间裁),`\|gap\|` | ≤ 200 bps/年 |
| E3 | headline 资金下全样本与 OOS 始终 ≥ 1 手 IC 可部署(IC 腿无 `lot` 跳过;ETF 腿的不足一手跳过只报告) | 满足 |

全部满足 ⇒ 执行 PASS;连同研究 PASS(#734)与 honesty 前置闸(#736 已过,序列不变)⇒ 本 pod **建议** confirmed,由 PM 裁决。

**有效性**(不满足 ⇒ 测量作废,不判):ETF 审计不 FAIL;ETF 持仓从不为负。
**报告项(不进判决)**:CNY 500k(< 1 手 ⇒ 混合书 = 100% ETF)与 CNY 100M(去颗粒度的纯执行诊断)两档、
纯期货书「之前」数字(用修好的闸复现 −224.7)、TE、成交笔数与佣金(分腿)、最低佣金补扣、预推 vs 引擎手数不一致次数
(podW 全样本见过 1 次,这里只报告)、`book_e2e_check` 内部 gap、执行后隐含 OOS 年化超额 = 研究 +8.09% + OOS gap。

## 计费

0 个新 alpha trial:权重、合约、换月规则、剩余规则全部继承,ETF 只是换了一条更干净的同一只基金的数据。
不写 ledger(执行测量);若有任何行写出,留在 scratch ledger 交 PM。

## 跑法

```bash
# fornax:podR 的输入 dump(与 #736 同一函数)+ 510500 jqdata 净值 / EODHD 交叉核对原始行
FORNAX_DIR=workspace/zc/pods-run-podX_ic_regate scripts/pod_fleet.sh deploy
ssh chi-chenheng 'cd ~/workspace/zc/pods-run-podX_ic_regate && CN_DATASET=~/dataset/cn_stock FORNAX_DATASET=~/dataset \
  PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podX_ic_regate/exec_regate.py --dump'
# 本地:rsync exec_inputs 回来后(repo 锁定的 nautilus-trader)
uv run python research/pods/podX_ic_regate/exec_regate.py
uv run python research/pods/podX_ic_regate/exec_regate.py --synthetic   # 离线冒烟 + TR 构造阳性对照
```
