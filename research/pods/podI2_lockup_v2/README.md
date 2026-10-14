# Pod I2 — 限售解禁回避筛 v2：500 只、整手可行的 zz1000 篮子 + 执行闸

Ticket **qs-2ytu.1** · family **`cn_lockup_supply`**（续 podI，不新开 family）· PM = Alpha Fleet。

> **本文件在任何真实数据运行之前提交（pre-registration）。** 臂、判据、试验计费都写死在这里和
> `eval.py` 的常量里；看到结果之后新加的任何臂都必须另行计费，并在 PR 里注明。

## 这一轮要回答的唯一问题

podI（`research/pods/podI_lockup_supply/`）在 **1000 只** zz1000 等权篮子上过了研究闸：回避
「未来 60 个交易日内解禁量 ≥ 流通盘 15%」的票，超额（筛后 − 不筛）Sharpe **2.00**、剂量反应
spearman **−0.84**。但有两件事从没做过（`docs/ideas/cn-lockup-expiry.md` ~L101）：

1. **1000 只等权在 $0.5M 上不可部署**（每只预算 CNY 3,600，17% 的票一手就超预算）。
   podI 的整手实测说 **500 只** 才是可行规模（每只 CNY 7,200，取整跟踪误差 0.119%/年）——
   但筛选的超额在 500 只篮子上还剩多少，**从没真跑过**。
2. **执行闸（`quant.experiment.book_e2e`）从没跑过。** `confirmed` = 研究闸 **且** 执行闸。

edge 只有 ~+0.59%/年，所以成本翻倍是决定性的压力测试。

## 机制（谁在另一边）

不变，见 podI README：限售股解禁日在发行时写死、提前公布；到期后低成本原始股东获准卖出 →
机械性供给冲击，微盘（流通盘小）受冲击最大。A 股禁个股做空，所以只能**回避**（负面筛选），
承接方是在解禁窗里被动持有的散户/指数资金。本轮不改机制、不改信号参数。

## 篮子与臂（pre-registered，共 2 个新 trial）

每月第一个交易日（podI 的 `rebalance_flags`，因果）从 **当日 PIT zz1000 成分**里选 500 只：

| 臂 | 选股规则（只用 t 时点信息） | 作用 |
|---|---|---|
| **A1 `cheap500` (headline)** | 当日**未复权**收盘价最低的 500 只 | podI 整手实测里取整误差最小的形态（每只预算 CNY 7,200，价格 ≲ 12 元，一手 ≲ 1,200 元） |
| A2 `hash500` | 价格 ≤ 36 元（一手 ≤ 每只预算的 50%）的成员里，按代码的固定哈希取前 500 只 | 选股规则稳健性：排除「效应只是低价股交互」 |

每个臂内，**同一个 500 只篮子**跑两本书：

- `basket`：500 只等权（**基准**，不计 trial，family `cn_ew_bench`，与 podI/podL 同口径）；
- `screen`：同篮子剔掉 `pressure_ahead ≥ 0.15`（rate2 = 解禁股/流通股，winsorize 3.0，前瞻 60 交易日）
  的票后等权；若剔空则回落满仓篮子（不择时）。

信号参数**全部继承 podI headline，不重扫**：阈值 0.15、窗 60、月度调仓、rate2。判决序列 =
**超额 = screen − basket**（两本书都过同一个 `run_experiment`、同一组 purged 折、同一成本）。

## 成本（不因小资金放宽）

- 研究闸成本 = `cost_profile("cn.stock")` 的 **central** 场景（fee 5.0 + spread 12.0 + impact 4.1
  = 21.1 bps 单边），**再按 500 只篮子的单票金额（CNY 3.6M / 500 = 7,200）套 5 元最低佣金地板**
  → `resolve_fee_bps(None, market="cn.stock", scenario="central", notional=7200)` ≈ **23.04 bps**。
- **2× 成本重跑**：两本书都按 2 × 上述成本（≈ 46.1 bps）重跑，超额再取差。
- 执行闸：`book_e2e_check(market="cn.stock", fee_bps=<同上 floored central>,
  starting_balance=CNY 3,600,000)`（$0.5M × 7.2），A 股 100 股一手、T+1、±10% 涨跌停由 yaml 驱动。
  另外从真实成交（fills）逐笔算 **5 元最低佣金的残余拖累**（地板超出已计入部分），screen 与
  basket 各报一份。

## 试验计费

继承 family `cn_lockup_supply` 的 **k = 84**（podI：7 臂 × 3 参数 × 2 个 universe = 42，ledger 里
zz1000 + hs300 并集记 84），本轮新增 **2**（A1、A2）→ 每次 `run_experiment` 传 **`n_trials=86`、
`use_ledger_trials=False`**（与 podL 同法：显式数字已含全部跨轮历史，pod 本地 ledger 再累加会重复计费）。
2× 成本重跑、执行闸、等权基准都是已计费配置的再评估，不新增 trial。

准入（PM, binding）：T ≈ 5.85 年（OOS 后半段 ≈1416 bars @242）；
`breakeven_sharpe(86, 1416, ppy=242)` = **1.706**。

## 判据（写死，按顺序判；第一条不过的即死因）

**研究闸 PASS = R1–R5 全过（R1–R4 判 A1 headline）：**

| # | 判据 | 门槛 |
|---|---|---|
| R1 | 超额序列的 Deflated Sharpe（实测偏度/峰度，`deflated_sharpe_gate`，n_trials=86） | P ≥ 0.95（正态矩下 ≡ 超额 Sharpe ≥ 1.706） |
| R2 | 2× 成本下的超额 Sharpe | ≥ 1.0 |
| R3 | 5 个 OOS 折里超额 Sharpe 为正的折数 | ≥ 4 / 5 |
| R4 | A1 篮子内的剂量反应（podI `dose_response`，前 20 日窗，空则回落 60 日窗） | `monotone_as_expected`（spearman ≤ −0.6） |
| R5 | A2 `hash500` 的超额 Sharpe | > 0（符号一致） |

**执行闸（confirmed 还需要）：**

| # | 判据 | 门槛 |
|---|---|---|
| E1 | `book_e2e_check` 对 A1 screen 书（OOS 窗口，CNY 3.6M） | verdict `ok`（\|gap\| ≤ 200 bps/年） |
| E2 | 配对执行超额：e2e CAGR(screen) − e2e CAGR(basket)，同引擎同费率 | > 0 |

E1 的 200 bps 容差是 edge（~59 bps）的 3 倍，单独不能证明 edge 活过执行，所以 E2 才是这条 edge
的真执行闸。

**判决：** R 全过且 E 全过 → **CONFIRMED**；R 全过、E 不过 → **REJECT (execution)**；
R 任一不过 → **REJECT**（死因 = 第一条不过的 R）。执行闸无论研究闸结果如何都跑并报告。

只报不判：逐折表、regime 切分、70/30 holdout、换手、超额与篮子的相关性、e2e 的整手跳过/截断、
最低佣金残余拖累、末折（最近 ~1.2 年）超额——podI 1000 只上末折为 −0.24，衰减迹象单独报。

## 怎么跑

```bash
# fornax（数据在那边）
FORNAX_DIR=workspace/zc/pods-run-podI2_lockup_v2 scripts/pod_fleet.sh deploy
FORNAX_DIR=workspace/zc/pods-run-podI2_lockup_v2 scripts/pod_fleet.sh run podI2_lockup_v2
FORNAX_DIR=workspace/zc/pods-run-podI2_lockup_v2 scripts/pod_fleet.sh collect podI2_lockup_v2

# 本地合成冒烟（无网络；podI 的合成面板，埋了剂量单调的解禁拖累 = 阳性对照，不是对真实数据的主张）
uv run python research/pods/podI2_lockup_v2/eval.py --synthetic
```

信号与面板工具复用 podI 的 `research/pods/podI_lockup_supply/cn_lockup_supply.py`（不复制）。

## Re-judgement (qs-2ytu.19, 2026-10-14) — verdict unchanged: REJECT (R1); execution gate FAIL → PASS

The execution gate above ran on a `BookNautilusEngine` that silently **denied** every order past
100/s and ignored the CNY 5 minimum commission (qs-m7rp, qs-qhxw; both fixed in #745). The screen
book had 54,526 denied orders and the basket had 54,290 (about 52% of all orders). podAG re-ran
the identical `execution_gate` call (0 trials) on #745 + #755. **E2 flips ✗ → ✓**: the paired
e2e excess is **+0.144%/yr** (it was −0.038%; vector +0.204%; 71% retained). **E1 still passes**:
the screen gap is −115.8 bps/yr (provisional), and the CNY 5 floor, now charged in-engine, costs
both books about 0.85%/yr. Research-gate criteria R1–R5 are unchanged by construction, so the
verdict is still **REJECT, death `R1_dsr_excess`**. The screen survives execution; its binding
constraint is the deflated Sharpe. Full tables: `research/pods/podAG_rejudge/README.md`.
