# 负面筛除（screen）必须按 excess 打分，不是按 book —— 一个测量层面的系统性错配

**日期：** 2026-08-02
**触发：** 复盘「六层 A 股另类数据」时发现 podI 的判决自相矛盾（顶层 `verdict: PASS`，headline `verdict: REJECT`）。
**状态：** 机制已确立并可复现；可部署价值有明确上界，见「这值多少钱」。

---

## 1. 结论先行

在**禁止个股做空**的市场里，任何负向信号唯一的可交易表达是**从已持有的篮子里剔除**（avoid screen），
而不是做空。而 screen 的 book 与篮子的相关系数天然 ≈ 1.00 —— 它的绝对 Sharpe 几乎全部是它**继承的
beta**。`deflated_sharpe` 闸杀掉这个 book 是**完全正确的**，因为它评的就是 beta。

可交付的主张在 **excess（screen 相对未筛篮子的增量）** 上。同一份 podI 数据，两种打分：

| 打分对象 | Sharpe | DSR | 判决 |
| --- | ---: | --- | --- |
| book（篮子 + screen） | 0.185 | P(real \| 84 trials) = 0.02 | REJECT ✗ |
| **excess（screen 的增量）** | **2.00** | **P(real \| 84 trials) = 0.99** | **PASS ✓** |

来源：`research/pods/podI_lockup_supply/excess_dsr.json`（该脚本的 docstring 已自陈
"the gate graded the wrong series"）。

**这个发现从未被提升。** podI 的 `results_zz1000_hs300.json` 顶层写 `verdict: PASS`、headline 写
`verdict: REJECT`、`failed_gates_on_deployable_arms: ["deflated_sharpe"]` —— 三者互相打架，票就那么挂着。

---

## 2. 证据（podI 解禁 avoid screen，zz1000，n=1416 交易日）

excess 序列全部性质，**两条腿都已计 `cost_scenario="central"`（A 股实测单边成本），且都是 purged-CV 样本外**：

```
年化超额        +0.586%
年化波动         0.292%
Sharpe           2.00
最大回撤        -0.295%
corr vs 篮子    -0.071        ← 与基础篮子近乎独立
胜率            55.6%
换手            2.02 ×/yr
DSR @ 42 trials  P=0.99  ok    ← 本 pod 自己的扫描宽度
DSR @ 84 trials  P=0.99  ok    ← 试验数翻倍的保守检验，仍过
```

成本核查：`excess_dsr.py` 对 book 和等权基准调用同一个 `run_experiment`，同一 `cost_scenario`，
excess 是两条**净值 OOS 序列**相减 —— 不是毛超额。

---

## 3. 这值多少钱（上界，必须先说）

**screen 的超额不能被独立加杠杆。** 一个独立 alpha 若 Sharpe 2.0 @ 0.29% 波动，理论上可放大到任意
目标波动；但 screen 的超额结构性附着在篮子上（它就是「篮子 A 减篮子 B」），无法脱离篮子放大。
**58.6 bps/年 就是 58.6 bps/年。**

且基础篮子本身很差：podI 的等权 zz1000 篮子是 **Sharpe 0.159 / 年化 3.65% / 波动 22.6% / 最大回撤 −44%**。
screen 把它从 3.65% 抬到 4.26%。

⇒ **screen stack 只有在基础篮子值得持有的前提下才成立。** 它是**收益增强**，不是新策略。
底座应当是已过双闸的 zz1000 微盘 sleeve，screen 叠加在其上。

按 <$0.5M 规模：单个 screen ≈ $2,930/年。叠 4–5 个不相关 screen ≈ +2–3%/年，
增量换手与跟踪误差都接近零。这是它真实的量级 —— 不多，但是**近乎免费且可叠加**的。

---

## 4. 重估机会有多大：未量化，且**不能**从 ledger 读出来

诚实的边界：`research/ledger_snapshot.parquet` 里 343 个 REJECT 中，**只有 22 个记录了 `delta_sharpe`
（对基准的超额），其中 0 个为正**。

所以这不是「ledger 里藏着赢家」—— 而是 **ledger 大部分根本没记录 screen 需要被评判的那个量**。
重估机会因此是**未被量化的**；量化它意味着**重跑**，不是重读。
（该快照亦已过期：不含 podI 的 `cn_lockup_supply` family。）

候选类（cn.stock、事件型、可改写成 screen 形状）：
`index_reconstitution`(best 0.98) / `shareholder_count` / `top_cn_issuance` / `billboard_flow` / `margin_flow`
—— 约 5 个家族。规模不大但真实。

---

## 5. 两份已归档 REJECT 的重读

两者都**不是「没信号」**，而是**信号的可交易一侧是负的，而 A 股禁止个股做空**：

- **`rejected/billboard_flow.md`** —— 机构席位净买入**强烈预示下跌**，残差臂 OOS Sharpe **−2.20**，
  每个 regime 均为负。绝对效应量是全 ledger 最大的。被拒是因为 long-only 骑着反向信号压到 −100% maxDD。
  **从未按 screen 形状测过。** → 本轮 `podM_billboard_screen` 正在补这一测。
- **`rejected/margin_flow.md`** —— 融资余额增速快的名字随后跑输（残差 rank-IC −0.012），
  机制干净（杠杆拥挤 → 跑输）但效应量极小，且 book 是 0.98 beta。

`cn_lockup_supply.py` 的 docstring 早已点破这堵墙：
> "the tradeable side of the event was the *negative* one, and single-name shorting is forbidden in
> A-shares, so the deployable book was the useless half."

---

## 6. podM 的设计要点（证伪臂才是主体）

剔除「刚上龙虎榜」的名字 = 剔除刚暴涨、高波动的名字 —— 这本身就是低波/短期反转暴露，会因为与龙虎榜
无关的原因产生正超额。故每个处理臂都配**同日、同数量**的对照臂：

- `ctl_random_s<seed>` × **3 个种子** —— 单次随机抽样本身是噪声估计。合成烟测上三个种子给出
  **+0.60 / −0.98 / −0.83**（跨度 1.6 Sharpe），证明单种子对照毫无意义。决策规则对**最好**的那个种子计分。
- `ctl_momentum` —— 按过去 20 日涨幅剔除同样数量。**这是真正的刀**：它是免费公开信息。
  若它打平龙虎榜臂，则席位级贵数据一无所加，诚实判决就是 REJECT。
- `ctl_onboard` —— 无视席位方向，只要上榜就剔。检验解析 `sales_depart_name` 的复杂度是否挣得回来。

**机制诊断**（`_mechanism`）在任何组合构造之前直接读前提：被标记名字 vs 未标记名字的次日收益差。
合成数据上它精确回收了注入的 **−12 bps/天**（k20 测得 −12.29，t=−6.79；k60 稀释到 −5.39，
因窗口盖过漂移结束后的日子）—— 因果接线端到端验证通过。

**预注册判决规则**（三条全中才算真发现，写死在 docstring 里）：
1. headline 臂的 excess 在**翻倍试验数**下过 `deflated_sharpe`；且
2. excess Sharpe 显著超过 `ctl_random` **和** `ctl_momentum`（各 +0.5 以上）；且
3. 计入实测 A 股成本后年化净超额 > 0。

其余一律 REJECT —— **包括「为正但与动量对照无法区分」**，而这恰是该机制最可能产生的结果。
