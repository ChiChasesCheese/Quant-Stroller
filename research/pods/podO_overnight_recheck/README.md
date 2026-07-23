# podO_overnight_recheck — 重裁 `overnight_anom_ts_etf`（ledger 唯一 c0-promoted PASS）

**机制**：美股宽基 ETF 的风险溢价几乎全部在**隔夜**（close→open）赚到，日内近乎为零
（Kelly-Clark 2011、Lou-Polk-Skouras 2019）。promoted book 持有 SPY/QQQ/IWM/DIA 过夜、
日内空仓，按 40 日隔夜动量逐标的开关。gross 层面这个溢价**是真的**（本 pod 实测
+3.38 bps/日、Sharpe 0.74、+8.88%/年，2004-01→2026-06）。唯一的问题是：
**有没有一种执行形态，让成本不把它吃光。**

跑法（三条路径，全部离线）：

```bash
# 本地重裁：直接读 git 里已退役的 committed baseline（+1.17 判决当年用的同一份面板）
uv run python research/pods/podO_overnight_recheck/eval.py --source git-baseline
# fornax 权威跑（EODHD raw，同因子复权，可回溯到 1993）
scripts/fornax 'QUANT_RAW_ROOT=~/workspace/zc/data_lake PYTHONPATH=src \
    python research/pods/podO_overnight_recheck/eval.py --source raw'
# 管线冒烟
uv run python research/pods/podO_overnight_recheck/eval.py --synthetic
```

---

## 1. 成本口径不一致的根因（三层，全部查实）

| 层 | 单边成本 | 出处 |
|---|---|---|
| **promoted 研究闸** | **0.0 bps** | `exp_id = overnight_anom_ts_etf_w40_c0` —— 后缀 `c0` 就是零成本 |
| 向量孪生（paper twin） | 0.6 bps | `papertrack._expected_returns` → `cost_bps("us.stock","aggressive")`（fee 0.0 + spread 0.5 + impact 0.1） |
| 实盘腿（LiveEngine） | **1.1 bps** | `LiveEngine._charge_fill_cost` 记 0.6，**再加上** `PaperBroker._fill_market` 把成交价挪动 `slippage_bps=0.5` |

三条结论：

1. **那个 +1.17 的 PASS 是零成本产物，而且是 12 组配置里的最大值。**
   family 全部 12 行 ledger：`c0` 档 w10/w20/w40/w60 = 0.85 / 1.01 / **1.17** / 1.09（只有 w40
   过了 DSR），`c5` 档全线 −1.17~−1.35，`c10` 档全线 −3.49~−3.60。也就是说，把成本从 0 提到
   5 bps，同一个信号从 +1.17 掉到 −1.17。**promotion 建立在一个不存在的成本假设上。**

2. **`−2.10%/年` 的 mean-drift 不是"发现了新成本"，是半个价差被记了两次。**
   `cost_profile("us.stock").aggressive` 已经含 `spread_bps=0.5`，而 `PaperBroker.slippage_bps=0.5`
   本身也是半价差 —— 实盘腿因此**穿越价差两次**，向量孪生只穿一次。本 pod 用 turnover 反推：
   `0.5 bps × 实测年换手` → 预测漂移 **−1.69%/年**，对上观测的 **−2.10%/年**（`drift_reconciles=True`）。
   剩余差额是 gate-on 比例与复利。**去重后诚实的单边全成本是 ~0.6 bps（aggressive）而不是 1.1。**
   本 pod 仍按 1.1 跑 headline（与实盘腿口径一致，保守），并在 `breakeven_scan` 里给出 0→20 bps 全曲线。

3. **那个 PASS 不是「未复权 open」造成的假 alpha。**（编排者要求核实的问题）
   +1.17 用的是 `research/overnight_anomaly_e2e.py` → `CsvBarStore(root="market_data")`，即
   commit `7043cc5f`(#195) 退役的 git-committed baseline。我把它从 git 里取回实测：
   `log(open/close)` 年漂移 SPY −0.006%、QQQ −0.014%、IWM −0.010%、DIA −0.004%（口径混用会按
   股息率漂移并在拆股日整倍跳变）；隔夜均值 SPY +2.59、QQQ +4.42、IWM +4.43、DIA +2.07 bps/日，
   与独立的 2005–2026 EODHD-raw 实测（+3.37/+4.55/+4.76/+2.96）一致；NVDA 最大的几个"隔夜"
   都落在真实财报跳空（2023-05-25 +26.1%）而非拆股日。**那份 baseline 是全 OHLC 复权的，口径干净。**
   ⚠️ 但**当前**默认基线（`.baseline_cache` ← `provision` ← `EODHDEODSource(adjusted=True)`）
   **是混用口径的**（复权 close + 未复权 open），做 session 分解绝不能用；用
   `quant.data.raw.raw_bars(basis="adjusted")`。本 pod 在数据加载处装了
   `adjustment_audit` 机器闸（隔夜日均 >50 bps 直接 abort）。

---

## 2. 盈亏平衡的单边成本（本票最有决策价值的数）

隔夜 book 每天两次换手，实测年换手 **356 sides/年**（gross 0.95）。gross 边际 3.38 bps/日 ÷
每天 2 sides ⇒

| 执行形态 | 年换手(sides) | **盈亏平衡单边** | 分 fold 区间 | @1.1bps | @2.8bps(central) | @9.7bps(conserv) |
|---|---|---|---|---|---|---|
| `plain`（每日往返） | 356 | **1.62 bps** | −0.25 ~ 5.37（中位 0.87） | +0.26 | −0.59 | −3.98 |
| `carry`（连续持有跨日） | **15.0** | **41.3 bps** | −5.5 ~ 310（中位 ~29） | +0.49 | +0.47 | +0.39 |
| `short_intraday`（多夜空日） | 713 | 0.69 bps | −1.08 ~ 2.47 | −0.23 | −1.19 | −5.01 |

**生死线在单边 ~1.6 bps，且极不稳定**：5 个 purged fold 里有 2 个的盈亏平衡低于 1 bps
（−0.25 和 0.70），意味着即便拿到 SPY 级别的完美执行，那两段也是亏的。中位数只有 0.87 bps。

用户真实执行成本落在哪一档：SPY/QQQ 的有效半价差约 0.5–1 bps，Alpaca 零佣金 ⇒ **乐观 0.6–1.1 bps**；
但收盘/开盘竞价的冲击、propshop 级别的碎单、以及 IWM/DIA 更宽的价差，把中枢推到
**central 档 2.8 bps** 一侧。**结论：真实成本大概率跨在生死线上或以上。** 这与 paper-track
观察到的 Sharpe 0.76→0.40、mean-drift 转负完全一致。

---

## 3. 执行形态抢救：能压到 1.6 bps 以下吗？

- **`liquid_core`（只做最窄价差的少数 ETF）——没救。** 按中位美元成交额排序做 K=2/3/4/6/8/12/16
  前沿：净 Sharpe 0.45(K=2) / 0.64 / 0.64 / 0.78 / 0.72 / 0.59 / 0.62，盈亏平衡 1.38~1.80 bps，
  **全程在 1.6 bps 附近横着走**。砍长尾不会把生死线抬起来 —— 因为长尾的价差宽，但它的隔夜溢价
  也更高（IWM 4.43 vs SPY 2.59 bps/日），两边同向抵消。这条路是死的。

- **`conditional_hold` + `carry`（连续持有跨日）——把成本墙推倒了，但代价是它不再是这个 alpha。**
  当今晚要持、昨晚也持时，开盘什么都不做：换手从 **356 → 15.0 sides/年（÷23.7）**，
  盈亏平衡从 1.62 → **41.3 bps（×25）**，headline Sharpe 0.74、2× 成本 0.73、
  conservative 档（9.7 bps）仍有 0.39。**成本免疫。**
  但是 —— 一道证伪对照直接把它按死：**同样的 carry 执行，把闸门换成普通 close-to-close 动量，
  Sharpe = 1.23，比隔夜动量的 0.74 还高（Δ = −0.48）**。隔夜信号不但没有增量信息，它比朴素趋势
  跟踪**更差**。carry 形态救活的是「40 日时序动量 + 低换手」这件事，跟隔夜异象无关。
  同时 corr(买入持有) = 0.69、beta = 0.41 —— 它是一个择时过的 beta book。
  （那个 1.23 的对照**不是候选**，只是对照：它是一个被写烂的 4-ETF 趋势跟踪，本 family 已累计
  176 次 trial，不该被当成新发现推上去。）

- **`overnight_minus_intraday`（多隔夜/空日内）——先验就该下调，实测确认死透。**
  正确复权口径下日内均值是 **+1.04 bps/日（正的）**，所谓"日内为负"的经典叙事在这四只 ETF 上
  不成立。做空日内 = 做空一个正收益，同时把换手翻倍到 713 sides/年、盈亏平衡砍到 0.69 bps。
  净 Sharpe +0.05、2× 成本 −0.56、DSR prob 0.006。

---

## 4. 裁决

| 臂 | 5f-OOS Sharpe | worst fold | 2×成本 | corr(BH) | sides/年 | mean drift | 盈亏平衡 | verdict |
|---|---|---|---|---|---|---|---|---|
| `recheck_full_cost`（**headline A**） | **+0.65** | −0.61 | +0.14 | 0.41 | 356 | +1.78%/年 | 1.62 bps | REJECT |
| `liquid_core` (K=4) | +0.64 | −0.78 | +0.16 | 0.42 | 355 | +2.15%/年 | 1.73 bps | REJECT |
| `conditional_hold` (carry) | +0.74 | −0.10 | +0.73 | 0.69 | **15.0** | +5.87%/年 | **41.3 bps** | REJECT |
| `overnight_minus_intraday` | +0.05 | −1.02 | −0.56 | −0.18 | 713 | −2.75%/年 | 0.69 bps | REJECT |

**(A) 建议：`overnight_etf` 降级，撤销 promoted 身份。** 同一配置、同一面板、只把成本从
0 换成与实盘腿一致的 1.1 bps，Sharpe 1.17 → **0.65**；worst fold −0.61；corr(买入持有) 0.41
已过伪装 beta 线；等权买入持有基准自己就有 Sharpe 0.57 而且不用每天交易两次；分区间看
**2010–2019 这十年净 Sharpe = 0.02**（异象最"经典"的十年，成本吃干净了），2022 −1.48。
在诚实的累计 176 次 trial 下 DSR prob = 0.30，闸门 FAIL。

**(B) 没有任何执行形态通过闸门。** carry 确实把成本墙推倒了（生死线 ×25），但证伪对照证明
它救的不是隔夜异象；作为独立 alpha 它 corr 0.69 / Sharpe 0.74 < 1.0，仍然 REJECT。

`n_trials = 176`：family 历史累计 144（复裁不重置）+ 本 pod 32 组
（3 window×2成本 + 7 K×2 + 5 条件×2 + 1 对冲×2）。`breakeven_scan` 是既有配置的成本敏感性
报告，不消耗新 trial。所有 ledger 行落在 pod 本地 `ledger/`，不污染 `research/ledger/`。

## 5. 已知边界

- 本地 headline 跑在退役的 committed baseline（2004-01→2026-06，与 +1.17 同源，可复现），
  fornax `--source raw` 可把窗口推到 1993 并换成 EODHD raw —— 两者应给出同量级结果，但未交叉对账。
- `overnight_minus_intraday` 的空头腿写在合成资产收益里而非权重面板里，`trade_mode_gate`
  看到的是 long-only book。美股可做空所以没有隐藏什么，但那道闸不构成对这条腿的检验。
- MOC/LOO 竞价的**真实**有效成本没有 tick 数据可测，本 pod 只能给成本敏感性曲线 +
  三档 profile，不能给"你的 MOC 到底是几 bps"。
- 未测：跨市场（欧洲/日本 ETF）的隔夜溢价是否有更高的 gross 边际以抬高生死线。
