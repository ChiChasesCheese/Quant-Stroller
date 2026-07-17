# 维度阶梯实验报告:小市场择时无增量,是不是只因维度不够?

> 承接跨市场检验(`cross_market_report_zh.md`)留下的核心疑问。本轮用**同市场对照**
> 把"维度"从"市场"里剥出来单独检验,并交付标准化全天候工具
> `quant.factortiming.allweather`。数字:`dimension_ladder_results.json`;
> 全部可复现(命令见文末)。CN 个股因子在 fornax(jqdata)构建,PIT + 可交易性过滤。

---

## 一、直接回答

**不是。维度是真燃料,但不是充分条件——还需要市场本身存在可择时的结构。**

上一轮跨市场比较有个混杂:低维市场(FX/CN/crypto)和高维市场(US)是**不同的市场**,
"没增量"可能是维度不够,也可能是那个市场本来就没信号。本轮把市场固定,只动维度:

| 对照臂 | K | KJ | OOS 窗口 | 择时(毛/净) | 静态 | **择时溢价 ± SE** | λ 仪表盘 |
|---|--:|--:|---|---|--:|--:|---|
| **US K=5** | 5 | 60 | 1983–2026(43年,n=516) | 0.62 / 0.49 | 0.51 | **+0.11 ± 0.17** | stable |
| **US K=20** | 20 | 540 | 1983–2026(同窗) | 1.09 / 0.94 | 0.64 | **+0.44 ± 0.19** | stable |
| **CN 指数臂(低维)** | 6 | 78 | 2021–2026(n=60) | 0.38 / 0.09 | 0.34 | +0.04 ± 0.46 | unstable |
| **CN 个股臂(高维)** | 15 | 330 | 2021–2026(同窗同网格) | 0.50 / 0.37 | 0.79 | **−0.29 ± 0.48** | unstable |

(溢价 = 毛择时 Sharpe − 静态 Sharpe;SE 为年化 Sharpe 的渐近标准误——CN 臂只有
5 年 OOS,SE≈0.46,任何 |溢价|<0.5 都在噪声带内。敏感性 min_train 96→84:CN 高维臂
溢价 −0.29→+0.10、λ 诊断 unstable→stable——**跨相邻协议翻符号 = 信号不可识别**,
这本身就是结论。净值一律按轮动层 ×2 腿成本,因子腿内换手未计,见第二节)

两条互补证据:

1. **US 阶梯(维度假说的正面证据)**:同一市场、同一 43 年窗口、同一配方,只把 K 从
   5 拉到 20(KJ 60→540),择时溢价从 +0.11 涨到 **+0.44**(约 2.3×SE),两臂 λ 都
   stable。**在有可择时结构的市场里,维度是溢价的放大器。**
2. **CN 对照(维度假说的否定证据)**:同一 A 股市场、同一窗口、同一月网格,把因子从
   6 个指数价差换成 15 个真正的个股横截面风格因子(KJ 78→330,数据质量大幅升级:
   PIT 成分、停牌/一字板过滤、jqdata 估值),择时溢价**没有出现**:−0.29 ± 0.48,
   相邻协议(min_train 84)翻成 +0.10、λ 诊断在 unstable/stable 间跳。**溢价对协议
   的符号都不稳 = 这段 A 股历史里因子的时序可预测性不可识别。** 维度给足了,
   信号没有,溢价就没有。

**所以完整答案:** FX/CN/crypto 上一轮的失败 = 维度不够(必要条件缺失)**且**
样本内可择时结构本就弱/不可识别(充分条件缺失)。US 阶梯证明修好维度确实有大
收益;CN 对照证明只修维度不修信号没用。对资管实践,这恰好是**好消息**:λ 仪表盘
+ 跨协议敏感性这两道事前检查,能在部署前区分"有信号可放大"和"无信号别开",
不用等亏钱才知道。

---

## 二、诚实的限制(结论强度标定)

1. **CN 臂 OOS 只有 5 年(2021–2026,SE≈0.46)**,且正好是 A 股风格最动荡的窗口
   (2021 抱团崩、2024 微盘流动性危机、2024-09 政策反转)。低功效:CN 的"无溢价"
   是"这 5 年识别不出",不是"永远没有"。绑定约束是数据史:24 个月形成期因子 +
   预测变量预热,2005 年起的数据只能给出这么长的 OOS。
2. **US 阶梯是最强证据**(43 年同窗),但 US K=5 那臂的 λ=0 基准(0.66)略高于择时
   (0.62)——低维下连 US 都吃不到稳定溢价,和论文的 KJ≈25 base 一致。
3. CN 因子库是价格量价 + 估值两族(16 个);没有基本面成长/质量族(jqdata financials
   的 PIT 财务可加,是下一步)。K=15 vs US 的 K=20 并非完全等广度。
4. 成本只计轮动层(因子间换手 × 各市场单边 bps);因子腿内部的月度调仓成本未计,
   A 股个股 L/S 的做空腿现实中需转融券/股指对冲替代。

---

## 三、全天候工具 `quant.factortiming.allweather`(交付)

**设计目标:把 #252 的复现引擎变成可部署、可审计、数据留存标准化的资管层。**

### 数据留存(hedge fund level 的关键)

所有市场的因子收益统一沉淀在**一个**标准化 store(`market_data/factors/`,
`(factor_id, date, ret)` 契约,git 版本化,增量去重):

| 前缀 | 市场 | 来源 | 数量 |
|---|---|---|--:|
| (无前缀) | us.stock | Ken French(vendor 拉取,cache-first) | 20 |
| `CN_*` | cn.stock | **fornax jqdata 个股横截面**(本轮新建) | 16 |
| `CNIDX_*` | cn.index | EODHD 指数价差(低维对照臂,独立池) | 6 |
| `FX_*` | fx.spot | Yahoo 8 大货币对 L/S 篮子 | 4 |
| `CRYPTO_*` | crypto.spot | OKX 周线复利成月频 | 5 |

刷新入口:`research/factor_timing_nagel/refresh_derived_factors.py`(FX/crypto/CN指数)
+ `cn_stock_factors.py`(fornax 上跑,产出 rsync 回来入库)。

### CN 个股因子库的构建纪律

- **PIT 宇宙**:hs300+zz500+zz1000 时点成分(3556 只,2005–2026),幸存者无偏;
- **总收益**:jqdata `pre_close` 复权(除权缺口不记成收益);
- **可交易性**:formation 日停牌(NaN)或一字板(high==low 且 |日收益|>9%)的名字
  两腿都剔除;十分位 L/S,每腿 ≥30 只才计数;
- **估值族 PIT**:pb/pe/ps/换手率/流通市值按 formation 日已发布值读取。

### API 与 CLI

```python
from quant.factortiming import load_factor_library, run_allweather, AllWeatherConfig
from quant.data.factors.store import FactorReturnStore

lib = load_factor_library(FactorReturnStore(), markets=("us.stock", "cn.stock"),
                          exclude=("CN_LTREV36",))   # 短史因子不截断池
res = run_allweather(lib, AllWeatherConfig(min_train=120))
res.summary()               # OOS 证据 + λ 诊断 + 换手/成本
res.target_weights          # 可部署的下期目标书(gross=1)
res.target_gross_by_market  # 分市场敞口归因
```

```bash
uv run quant allweather --markets us,cn,fx --min-train 96 --exclude CN_LTREV36
uv run quant allweather --markets us --json   # 机器可读
```

### λ 风控仪表盘(部署前的红绿灯)

| 状态 | 含义 | 处置 |
|---|---|---|
| `stable` | λ 年度重选停留在同一数量级 | 择时书可考虑部署(必要非充分) |
| `pinned_max` | 引擎持续选最大收缩 = 自认无择时信号 | **持有静态书,别付择时换手** |
| `unstable` | λ 在数量级间横跳 = 验证样本不足以识别 | **视为未证实,不部署** |

本轮实测:US 两臂 stable(且溢价真实)、CN 两臂 unstable(且溢价是噪声)、
默认全池(us+cn+fx)pinned_max(引擎自认无信号)——三种状态全部在真数据上出现
且与事后 OOS 表现一致。**这个仪表盘就是"全天候"的
含义:有信号吃信号,没信号自动退回静态多因子书,失效模式是有界的。**

### 可部署目标书

`run_allweather` 额外做一次**部署时**计算:λ* 用全部已完成验证块重选(回测协议的
自然延伸),KNS 权重在全样本上估计,经当期(未滞后)预测变量坍缩成每因子权重,
gross 重标为 1,戳记 `target_asof`。这是接 `quant.portfolio` pod/book 的入口。

---

## 四、下一步(按性价比)

1. **CN 基本面族**(jqdata financials PIT):把 CN 库从 16 → 25+,补齐质量/成长维度,
   同时把 CN 阶梯的"广度"轴做实(现在 K=15 里估值/量价相关性高,有效维度 < 15)。
2. **λ 仪表盘接 web 报表**:`quant.web` 加一块 allweather 面板(工程小、信息大)。
3. **正式闸门**:US K=20 书过 `run_experiment`(purged-CV/DSR/PBO)+ `book_e2e`,
   进 ledger 成为正式候选(目前是研究协议,未过双闸)。
4. JKP 131 因子(fornax/WRDS 授权后)直接入同一 store,`market_of` 加前缀即全线打通。

---

## 五、复现

```bash
# CN 个股因子库(fornax 隔离 worktree)
ssh chi-chenheng 'cd ~/workspace/zc/ft_allweather && CN_DATASET=~/dataset/cn_stock \
  PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/factor_timing_nagel/cn_stock_factors.py'

# 派生因子刷新(本地)+ 维度阶梯 + 全天候 CLI
uv run python research/factor_timing_nagel/refresh_derived_factors.py
uv run python research/factor_timing_nagel/dimension_ladder.py
uv run quant allweather --markets us,cn,fx --min-train 96 --exclude CN_LTREV36

# 测试
uv run pytest tests/test_allweather.py tests/test_factor_timing_engine.py -q
```
