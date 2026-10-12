> **归档说明(2026-09-13)**:本目录从未合并的 PR #633(分支 `worktree-crisis-regime-factor`)抢救而来,只保留报告(REPORT/METHODOLOGY/LITERATURE)与结果 JSON/HTML。产生这些结果的脚本依赖 `quant.alpha.crisis`(该包未合入 main),脚本本身留在原分支,未随本目录入库。判决:解释力成立,按 Sortino 是 REJECT。

# research/crisis — 危机拐点因子战役

**一句话结论:这套判据的解释力是真的,但不可交易。** 中位领先顶部 200–260 个交易日、
信用利差走阔在 13/13 次危机前触发;但按配置问题的正确目标函数(Sharpe/Sortino)判,
单资产与多资产两种框架都是 **REJECT**。真正提高 Sortino 的是完全不预测的东西:
逆波动风险平价(1.243)与 MA200(1.054)。

先读 **`REPORT.md`**(完整结论 + 诚实边界),再看 **`campaign_summary.html`**(战役总览图)。

---

## 从哪读起

| 想知道 | 读 |
| --- | --- |
| 结论是什么、边界在哪 | `REPORT.md` |
| 一眼看完整个战役 | `campaign_summary.html` |
| 三张关键证据图 | `crisis_report.html` |
| 事前声明了什么(方法论合同) | `METHODOLOGY.md` |
| 学界到底支持什么 | `LITERATURE.md`(619 行,一手核实,不可核实处标 unverified) |
| 数据从哪来、滞后多少 | `*_manifest.json` |

**`METHODOLOGY.md` 是本轮的方法论合同** —— 它在跑任何实验之前写死了要测的轴、验收判据和
失败判据。之后所有结论都必须对着它交账,包括那些不利的。

---

## 实验脚本(按依赖顺序)

| 脚本 | 回答什么 | 结果 |
| --- | --- | --- |
| `fetch_kenfrench.py` | 1926+ 因子/组合库 | 279 parquet |
| `fetch_indices.py` | 34 市场指数面板 | 34 parquet |
| `fetch_positioning.py` | AAII/FINRA/Ritter/Shiller/CBOE | 8 parquet |
| `fetch_fred.py` | 利率/信用/货币 81 序列 | 81 parquet |
| `axes.py` | 所有轴的构建 + 滞后口径(**共享模块,非入口**) | — |
| `us_century_e2e.py` | 美股百年,`--stack french\|macro\|full` | 逐事件回撤削减 |
| `crisis_e2e.py` | 34 市场跨市场泛化 | +2.89pp,33/34 为正 |
| `convexity_e2e.py` | 尾部效应该用凸性表达吗 | **REJECT**(不加深左尾) |
| `crisis_book_e2e.py` | 执行闸(BookNautilusEngine) | 保真度 **PASS**(−29bps/年) |
| `attribution_e2e.py` | 按 Sortino 判 + 逐轴贡献度 | **REJECT**(0.659 vs 0.748) |
| `multiasset_e2e.py` | 股/债/现金配置 | **REJECT**(1.027→0.874) |
| `capacity_ceiling_e2e.py` | 是维度不够吗 | **不是,是样本问题** |
| `resonance_e2e.py` | 跨市场共振 + 中美共振 | 天花板 4.1%→8.5%,仍差 2 倍 |

数据落在共享 lake(`data/raw/`,与主 checkout 共用,**不入库**)。
抓取脚本可重跑且跳过已存在文件。

---

## 三个比判定本身更有复用价值的发现

1. **不是模型太简单,是危机次数太少。** 完美先知可得 +1.011 Sortino;这些轴用尽**后见之明**
   只够 +0.035(3.5%);估计权重的代价 +0.126 = 信号本身的 **3.6 倍**。独立全球危机周期只有
   约 10–15 个(2008 同时砸中所有市场),**特征工程增加不了它** ⇒ 加维度只会抬高估计代价。
2. **价格派生的轴高度共线。** 加入跨市场共振后,共振轴**单独**的信息量是五条价格轴合计的
   **1.9 倍**。诊断被证实 —— 但天花板仍只到 8.5%。
3. **中美共振几乎不存在。** 美/A 股相关性均值 +0.067,危机共振增幅仅 +0.05,2008 年为负;
   对照 A股/港股增幅 +0.24(5 倍)。⇒ A 股是主要市场里对美股**最正交的分散资产**,
   但不是危机信号。

---

## 四个必须记住的量测口径坑(每一个都会改变结论)

1. **lift 要用「最差收益日」而非「水下最深日」。** 后者奖励迟到的指标:一个完美先知
   (恰好崩盘段开启、反弹时关闭)在收益口径拿 >3,在水下口径只有 1.16 —— 因为水下最深的
   日子多数是**恢复期**,那时持有现金是成本不是节省。
2. **评分要从所有轴暖机完毕才开始。** 1926 起点的全样本最大回撤完全由 1929 决定,而 1929
   落在任何慢变量的暖机区里;拿 MA200(200 天暖机)比展开分位数,比的是暖机长度。
3. **回撤要逐事件报。** 16 次危机是 16 个观测;单一最大值只有 1 个观测,而且永远是 1929。
4. **目标函数决定结论方向。** 只报回撤 = 任何减仓都能改善的口径。`metrics()` 现在把
   Sharpe/Sortino/Calmar/MaxDD/CVaR 一次全部输出并有测试断言,**任一方向都无法被单独引用**。

---

## 诚实边界

- **两个口径方向相反**:逐事件(危机窗口内)为正且跨 34 市场复现;全期风险调整为负。
  因为闩锁在恢复期仍减仓、**自己制造回撤**。引用时必须同时给出。
- 按双闸标准**仍不是 confirmed**:执行保真度过了,全期风险调整为负。
- macro 三轴(利率/信用/M2)**只有美国**;全球曲线已入湖但未接进跨市场栈。
- M2/CPI 只做 30 天滞后,**不是真 PIT**;诚实升级是走 ALFRED vintage 适配器。
- 事件发现器漏掉 1937(要求「创新高才算一段结束」,而 1929 后十几年没创新高)——
  这是定义的已知后果,不是 bug。
- IPO 轴滞后取 31 天而非 vendor 的 365 天,理由是「上月有几家公司上市」本身是实时公开事实。
  **这是一个判断,不是数据事实。**

---

## 下一步(已量化)

还需约 **2 倍**于现有全部信号量的独立信息,且必须是**不同种类**的轴 ——
再加同类的价格衍生量没有用,那只是把共线性再放大一次。剩两条真正正交的候选:

1. **期权隐含的风险中性分布** —— 不是 SKEW 指数(已证否,lift 0.72),是真实的 RND。
   这是市场对崩盘概率的**定价**,与价格路径正交。缺口:没有美股期权历史链数据
   (仓内只有加密 Deribit 与 CN 期权,**可先在加密上验证机制**)。
2. **真实仓位/流量** —— FINRA 融资余额已入湖但只到 1997、月频滞后 30 天,
   尚未进跨市场天花板测试。

按现有证据,**期权隐含分布是唯一可能把天花板抬到可部署水平的东西**。

---

## 顺带查出的仓内 bug(建议单开票)

`src/quant/data/macro/sources/cboe_volume_src.py` 供的 `PCR_TOTAL` / `CBOE_OPT_VOL` 读的是
CBOE 一个 **2019-10-04 起就冻结的 CSV**,静默失效约七年且无任何告警。

---

## 复现

```bash
uv run python research/crisis/fetch_kenfrench.py
uv run python research/crisis/fetch_indices.py
uv run python research/crisis/fetch_positioning.py
uv run python research/crisis/fetch_fred.py
uv run python research/crisis/us_century_e2e.py --stack macro
uv run python research/crisis/crisis_e2e.py
uv run python research/crisis/attribution_e2e.py
uv run python research/crisis/multiasset_e2e.py
uv run python research/crisis/capacity_ceiling_e2e.py
uv run python research/crisis/resonance_e2e.py
uv run pytest tests/alpha/test_crisis_states.py      # 40 passed
```

代码在 `src/quant/alpha/crisis/`:`states.py`(18 条轴)/ `composite.py`(合成 + 闩锁 +
现金映射)/ `forensics.py`(以危机事件为采样单位的取证台)/ `exposure.py`(敞口 + 笨基线 +
逐事件回撤)。
