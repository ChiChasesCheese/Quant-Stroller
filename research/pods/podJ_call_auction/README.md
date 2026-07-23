# podJ_call_auction — 开盘集合竞价订单簿失衡

**机制一句话**：A 股每天 09:15–09:25 跑一次集合竞价，09:25 一次性撮合出唯一清算价（它*就是*当日开盘价）。
这是全天唯一一个「隔夜信息一次性集中释放」的批量撮合时点——必须交易的机构把有信息的单打进去，散户
在这里追隔夜的头条。撮合完成后残留的五档挂单簿（fornax `cn_stock/call_auction/call_auction_<year>.parquet`，
2016–2026，约 2600 只/日，~1050 万行）就是这场信息释放留下的痕迹。

## 为什么可能有 alpha / 谁在另一边亏

- **订单簿失衡（OIB）**：撮合后仍挂着的买盘远多于卖盘，说明有一批买方按限价挂着、没被满足——他们的
  需求会外溢到 09:30 之后的连续竞价。另一边亏的是把流动性挂在竞价里、被隔夜信息逆向选择的做市/散户挂单。
- **竞价成交量异常**：竞价量突然是自身近 20 日中位数的数倍 = 关注度冲击。另一边是被「热闹」吸引来的追涨盘。
- **竞价跳空**：散户在竞价里追涨（跳空高开）往往在盘中被机构派发，是典型的均值回归来源。

## 五个臂

| 臂 | 构造 | 可部署 |
|---|---|---|
| `oib_tail_hold5`（**headline**） | 五档**金额加权**失衡，取横截面前 3%，5 日重叠持有，long-only | ✅ |
| `auction_volume_shock` | 竞价成交量 / 自身近 20 日**滚动中位数（不含当日）** | ✅ |
| `auction_gap_reversal` | 竞价清算价 / 昨收 − 1，取**负号**（追涨→回归） | ✅ |
| `composite` | 三个特征横截面 z-score，用 `quant.model.combine.ic_weight` 因果 IC 加权合成（**符号是学出来的**，不手工设定） | ✅ |
| `ls_diagnostic` | OIB 多空美元中性（`market=None`）——A 股个股不能做空，**不可部署**，只用来读去 beta 后的 specific edge | ❌ |

外加两个单配置稳健性跑：`oib_ewma20_hold1`（用 20 日 EWMA 平滑代替持有期降换手）与
`oib_exec_at_close`（把成交假设退到当日收盘的保守版本）。以及一条等权篮子基准，让每个 long-only 臂
都能报 **excess-over-EW Sharpe**——A 股 long-only 的裸 Sharpe 大头是 beta，那个超额才是真 alpha。

## 成本墙前沿怎么读（本 pod 的核心交付物）

`results.json` 的 `cost_frontier` 是一张 `hold × frac` 网格，每格四个数：

| 列 | 含义 |
|---|---|
| `gross_sharpe` | 同一信号在 `fee_bps=0` 下的 5 折 OOS Sharpe——**信号本身**有没有东西 |
| `net_sharpe` | 收 A 股实测中枢 **21.1 bps 单边**（`cost_scenario="central"`）后的 Sharpe |
| `turnover_annual` | 实测年化单边换手 `mean(Σ\|Δw\|) × 243` |
| `breakeven_bps_one_way` | `mean(gross 每 bar 收益) / mean(Σ\|Δw\|) × 1e4`——**成本墙的位置**：单边成本超过它，这一格就归零 |

读法：沿着 `hold` 往下走，`turnover_annual` 大致按 `1/hold` 下降（重叠组合每天只换 1/hold 的仓），
`breakeven_bps` 则大致按 `hold` 上升。**但 gross Sharpe 也会随 hold 稀释**——如果信号在 1–2 天内衰减完，
拉长持有期只是在用不带信息的天数摊薄它。判决点就是：`breakeven_bps` 第一次超过 21.1 的那个 `hold`，
以及在那一格 `gross_sharpe` 还剩多少。合成冒烟里这条线出现在 `hold≈5`（breakeven 30–35 bps），
但那是合成数据里**不衰减**的植入信号；真数据上竞价信号几乎肯定是当日衰减的，所以预期真跑时
`hold≥10` 的格子 gross 会塌掉，形成「gross 够高的格子换手太高 / 换手够低的格子 gross 已经没了」的夹击。

即使全网格 REJECT，这张表本身就是交付物：它把「A 股日频微观结构信号的成本墙在 20–40 bps 盈亏平衡
之间」这句话钉成了数字。同类范式见 `research/intraday_reversal_costaware.py`、`research/maker_taker_costwall.py`。

## 坑（都已在代码里正面处理）

1. **可成交性 / 前视**。信号 09:25 可得，最早只能在开盘成交。喂给引擎的价格面板是**后复权开盘价**
   （`open × factor`），引擎的一根 bar shift 让 t 日形成的权重赚 `open[t+1]/open[t]−1`——从**当日开盘价**
   起算，不是昨收、不是当日收盘。`truncation_invariance` 闸逐 bar 验证这一点。保守版 `oib_exec_at_close`
   换成后复权收盘面板做对照。
2. **竞价一字涨停必须剔除**。这类票 OIB = +1（无人卖），却**根本买不到**——不剔除就是本数据集最经典的
   假 alpha 来源。判据用 `current >= high_limit` **或** `a1_v == 0`（后者更准：有些票在限价下一跳清算但
   卖档全空）。剔除比例逐项记在 `diagnostics.exclusion_by_reason_frac_of_priced`。
3. **`current <= 0` 不是随机缺失**。竞价未产生成交的行占比 2018 年 10.3%、2025 年 0.94%，**系统性随时间下降**。
   后果：早期 fold 进入横截面的股票数比晚期少，fold 间 Sharpe 差异不能直接读成「信号不稳」。
   `diagnostics.yearly_coverage` 逐年报「有信号的股票数 / PIT 有价格的成分股数」。
   更重要的是：这是**信号侧**排除，**不是收益侧**——被排除的票仍保留价格 bar、仍在等权基准篮子里，
   否则会造成幸存者偏差。
4. **五档里的 0 价档位是「无挂单」，不是「零价成交」**。`auction_features` 把非正价档位当缺席处理，
   既不计量也不计金额；否则一个 0 价档能凭空给卖方灌进无限量、直接翻转失衡符号。
5. **复权**。竞价跳空用 `竞价价 × factor / 后复权昨收 − 1` 计算，两边同一复权空间；混用原始价和复权价
   会在每个除权日凭空造出一个跳空。涨跌停界（`high_limit`/`low_limit`）是**未复权**报价，只能和未复权价比。
6. **`pct_change(fill_method=None)`**，`paused == 0` 才留 bar。
7. **重叠持有 ≠ 低换手**。`hold=5` 的重叠组合年化换手仍在 ~95x（每天换 1/5 的仓），`hold=20` 才降到 ~25x。
   合成冒烟实测证实了这一点——「持有 5 天」听起来低频，实际每年还要付 95 × 21.1bps ≈ 20% 的成本。

## 怎么跑

```bash
# 本地合成冒烟（无网络、无 fornax，端到端跑通所有臂 + 所有排除分支）
uv run python research/pods/podJ_call_auction/eval.py --synthetic

# fornax 真跑（主池 zz1000 微盘 PIT 成分）
scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podJ_call_auction/eval.py'
# 流动性对照（hs300 大盘）
scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podJ_call_auction/eval.py --universe hs300'
```

`--years 2020,2021` 可以只跑部分年份做快速排查。结果写 `results.json`（gitignored），
合成收据写 `results_synthetic.json`（committed）。每个臂的 ledger 落在 pod 本地 `ledger/`，
不污染主 `research/ledger/`。

## 诚实的 n_trials

单次调用 `N_TRIALS = 26` = 成本前沿 4 holds × 3 fracs (12) + 四个臂 × 3 fracs (12) + `oib_ewma20_hold1` (1)
+ `oib_exec_at_close` (1)。2× 成本重跑与 gross/net 对照跑的是**同一配置**、不是新假设，但它们仍然各自写一行
ledger，所以累计 DSR 只会更严、不会更松。跑第二个 universe（hs300）时 `family_history` 会自动把第一次的
预算加进来——这是机制，绕不过去。
