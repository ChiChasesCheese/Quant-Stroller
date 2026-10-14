# 公开 alpha 因子库 —— 归档与可组合性

网上公开的 alpha 分两层:**短周期价量工厂**(Alpha101 / GTJA191 / qlib,单个弱、数量大、靠 ML 拼)和**同行评审的少量强异象**(OSAP / 学术因子,偏基本面、当先验)。本页归档规模、输入、**本仓库真实可算性**(以 `src/quant` 为准)、出处/许可,以及**怎么组合而不踩多重检验**。

> 状态口径:**已接入** = 有 `FactorSpec`/`load_*` 一等公民入口;`设计可复用` = 有数据/算子但无一等公民 zoo loader;`数据门控` = 缺输入轴。

## 归档表

| 库 | 数量 | 输入 | 本仓库状态 | 开源出处 / 许可 |
|---|--:|---|---|---|
| **WorldQuant Alpha101** | 101 | O/H/L/C/V/vwap/returns/cap | **已接入** [`load_alpha101()`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/library.py)(via ta_cn,`--extra alphas`);industry/cap 依赖式跳过并报告 | 实现:ta_cn(wukan1986, MIT);公式:Kakushadze 2016, arXiv:1601.00991 |
| **国泰君安 Alpha191** | 191 | OHLCV + vwap + amount + benchmark | **已接入** [`load_alpha191()`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/library.py);benchmark 依赖式跳过并报告 | 实现:ta_cn(MIT);公式:GTJA 2017《基于短周期价量特征的多因子选股体系》 |
| **qlib Alpha158 / Alpha360** | 158 / 360 | 滚动价量特征 | **已接入(设计复用)** [`alpha/systematic.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/systematic.py) + [`alpha/catalog.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/catalog.py)(JSON 表达式集);纯价量,CN/US 可算 | github.com/microsoft/qlib, MIT |
| **社区 `ta` 指标** | 动量/趋势/波动/量能枚举 | OHLCV | **已接入** `load_ta()`(同 `library.py`) | ta(bukosabino, MIT) |
| **Chen-Zimmermann OSAP** | ~212 已发表异象 | 价量 + 基本面(PIT) | **未接入;暂不做**(票 `qs-aec`,见下节)。jungle 种子仅引用命名,≠ zoo loader | openassetpricing.com;Chen & Zimmermann 2022, *Critical Finance Review* |
| **A 股基本面因子(JKP 簇)** | 73 | jqdata PIT 三表 + 市值 | **已接入 catalog**(origin `fundamental_cn`,[`alpha/fundamental_cn_specs.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/fundamental_cn_specs.py),qs-v6mg #703);仅 `cn.stock`,catalog 首个非价量 origin。≠ OSAP zoo | 定义:Jensen-Kelly-Pedersen, *JF* 2023(github.com/bkelly-lab/jkp-data);A 股实现自研 |
| **学术因子集**(FF5+mom / AQR / q5) | 5–10 | 基本面 + 价量 | **部分在仓**(BAB/value/mom 等已按 family 实测;多数 REJECT)。无统一「学术 zoo」loader | Ken French · AQR · global-q.org |

**开源纪律**:实现任何一套时,在因子 `tag`/docstring 注明**来源 + 论文/研报 + 原始许可**;我们的实现是「按公开公式的独立复现」,不搬运受限代码。

## 决策(qs-aec):暂不做 OSAP 一等公民 zoo loader

**结论(2026-07-19):** 确认**不做** `load_osap` / `FactorSpec` zoo / ideas 讲解页;保持文档「未接入」。不做假 loader。

| 调查项 | 事实 |
|---|---|
| 代码入口 | `library.py` 仅有 `load_alpha101` / `load_alpha191` / `load_ta` / `load_tsfresh`;**无** `load_osap` |
| catalog | `catalog.py` origins 不含 OSAP(2026-08 起有 A 股 `fundamental_cn`,JKP 定义,非 OSAP);`compute_library` 只解析 OHLCV(+vwap/returns/amount/advN),缺 industry/cap/benchmark/FF 即 skip |
| jungle 种子 | `seeds_crossmodal.py` ~6 条跨模态先验,**引用** Chen-Zimmermann / Basu / FF / Novy-Marx **命名与公开定义**;不是 ~212 异象 zoo,也不走 `FactorSpec` |
| PIT 输入 | CN:`FundamentalProvider`→jqdata PIT;US:EDGAR raw via PIT。两端都**不够**对齐 OSAP 全目录(多数 predictor 要 Compustat/CRSP 式字段、行业、滞后与发布日历) |
| 外部包 | `openassetpricing` = 预计算 US 面板/收益(年更、死亡地图先验),**不是**本仓 fornax PIT 路径;包进 loader 会伪造「可算」 |

**为何不做小 seam:** 没有真实 PIT 输入轴就挂 `FactorSpec`/`compute_library`,等于把参考目录伪装成已接入 zoo——比「未接入」更糟。小规模「仅命名引用」已在 jungle 种子完成(票 `qs-sr5`)。

**何时重开:** (1) 有可 hermetic 注入的 PIT 基本面面板覆盖 OSAP 公式所需字段子集;(2) 对齐 openassetpricing **公开定义**(独立复现,不搬受限代码);(3) 新 `load_osap*` + catalog origin +  scoped 测试 + ideas 页。在此之前 OSAP = **参考目录 / 衰减先验**,不作生产 feed。

## 在我们数据上的可算性

| 底座 | 有什么 | 适配 |
|---|---|---|
| **CN A-share**(fornax jqdata) | OHLCV + `money` + `avg`(≈vwap) + 市值 + PIT 财务三表 + PIT 指数成分 | **最富** —— Alpha101 / GTJA191 / qlib 系统特征可算;OSAP **无 loader**(已自建 73 条 JKP 基本面因子 `fundamental_cn`,≠ OSAP zoo) |
| **US / 全球 EOD**(raw / baseline) | OHLCV;cap/amount 视源 | Alpha101 大部分(vwap 近似)、qlib 系统特征;cap 依赖式略 |
| **FX / 商品 / crypto** | 多为 close/OHLC,部分无 volume | alpha 工厂受限;更适合 TS / carry / value |

算子原语([`quant.alpha.operators`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/operators.py):`ts_rank` / `delta` / `correlation` / `decay_linear` / …,全因果)是 zoo 的共同底座。批算入口:`compute_library`。

## 怎么组合(关键:别踩多重检验)

**错**:191 个各跑一遍 `run_experiment` 挑最好——那是 191 次试验,DSR 把你 haircut 到死,且必然选出运气冠军。

**对**(框架已有零件):

1. **当特征不当策略**:alpha → [`alpha/features.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/features.py)(`cs_zscore` / `cs_rank` / `neutralize` / `winsorize` / `lag`)标准化成因果特征面板。
2. **先去冗余**:191 个高度共线(有效独立维度大概 10–30)。用 [`alpha/orthogonalize.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/orthogonalize.py) 或 PCA/聚类砍掉重复,估**有效 breadth**。
3. **因果 ML 集成**:[`model/combine.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/model/combine.py)(`rolling_ridge` / `ic_weight`)把 N 个 alpha 压成**一个**横截面分数——**验证这个集成,不是每个 alpha**,`n_trials` = 模型/特征搜索的真实次数。
4. **CPCV 出分布**:[`experiment/splits.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/splits.py) combinatorial purged CV → 集成 OOS Sharpe 的**分布**(PBO/DSR 要的就是它);跨配置见 `cpcv_pbo`。
5. **可解释性**:IC 衰减([`alpha/decay.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/decay.py))+ 特征重要性,确认钱来自哪些 alpha、经济上是否讲得通。
6. **当一条 breadth sleeve 进 Pod book**:与正交凸性腿拼——宽 breadth 横截面 + 危机凸性腿,才是 hedge-fund 结构。勿复活已证伪单因子 lead。

**差异化**:所有人都建 alpha 动物园,几乎没人**诚实验证**。我们有 PIT + 生存者无偏数据 + 反自欺闸门(DSR/PBO/CPCV/MinTRL)——能分清集成是真 alpha 还是过拟合。闸门为何必要:[为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [统一因子目录](../deep/factor-catalog.md) |
| 下游 | [弱信号集成 API](signal-ensembling.md) · [策略家族图谱](strategy-families.md) |
| 同域 | [因子风险模型](factor-risk-model.md) · [实验框架](experiment-framework.md) |
| concepts / deep | [从想法到信号](../deep/signal-engineering.md) · [qlib 挖矿实验室](../deep/qlib-alpha-lab.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](capabilities.md) · [研究总账](../research-log.md) · [Alpha-Jungle](../ideas/alpha-jungle-llm-mcts.md)
- **源码:** [`alpha/library.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/library.py) · [`alpha/systematic.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/systematic.py) · [`alpha/catalog.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/catalog.py)
- **外部:** Kakushadze 2016; Chen-Zimmermann OSAP(参考目录,非本仓 loader);qlib Alpha158 设计笔记
