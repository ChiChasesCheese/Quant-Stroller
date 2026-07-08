# 统一因子目录:两千个因子如何归一、打标、过闸、可浏览

> 前置阅读:[alpha 从哪来又为什么消失](where-alpha-comes-from.md)、
> [qlib 挖矿实验室](qlib-alpha-lab.md)、[数据层分层与自动化](data-layer-and-automation.md)。
> 本页讲的是 2026-07-08 因子库战役落地的**目录层**:仓库里所有因子源如何汇成一张
> 可浏览、带判决的总表。

## 为什么需要一个目录

到 2026 年中,这个仓库已经从五个方向积累因子:自研生成器的机制模板、两套公共
alpha zoo(WorldQuant 101 / GTJA 191)、qlib 的 Alpha158/360 表达式集、网络蒸馏的
论文种子、以及历轮手写研究的 ledger 判决。它们各有各的格式——有的是 Python 函数,
有的是 qlib 表达式字符串,有的是 pandas 公式,有的只剩一行 ledger 记录。**同一个
问题("我们试过什么?哪些活着?")要翻五个地方才能回答。**

`quant.alpha.catalog` 把它们归一成一个 `CatalogEntry` schema:

| 字段 | 含义 |
|---|---|
| `id` / `family` / `origin` | 唯一键 / 研究方向(与 ledger 的 family 同义)/ 来源(九选一) |
| `formula` / `mechanism` / `inputs` | 公式原文(qlib 表达式原样保留)/ 机制一句话 / 需要的原始面板 |
| `source` / `license` / `published` | 出处(实现库+论文)/ 许可证 / 发表时间 |
| `tags` | 风格分面(momentum/reversal/volatility/…),确定性关键词映射 |
| `status` / `sharpe` / `dsr_prob` / `n_runs` | join ledger 的诚实判决(按族取最优 run,与记分板同口径) |

两条设计纪律:**缺源如实报告**(`alphas` extra 没装时 ta_cn/ta/tsfresh 进
`skipped_sources`,绝不静默少一截),**每个上过闸的族都可浏览**(手写研究轮只存在于
ledger,就生成 `origin="ledger"` 行;`vault_<family>` 前缀被 join 看穿)。

## 九个源,一个注册面

| origin | 数量 | 接入方式 |
|---|---|---|
| generator | 1118 | `quant.alpha.generator` 机制族 x 窗口模板(含 pairwise 复合) |
| qlib_alpha360 / qlib_alpha158 | 360 / 158 | 隔离环境机器导出 JSON(`qlib_lab/scripts/export_expressions.py`),主环境零 pyqlib import |
| alpha191 / alpha101 | 191 / 101 | ta_cn(wukan1986,MIT)——社区实现,不重抄公式 |
| tsfresh | 193 | simple 计算器 x 参数网格,`fn = close.rolling(126).apply(...)` 真可算 |
| ta | 77 | bukosabino ta(MIT),函数 API 程序化枚举(必填参数 ⊆ OHLCV 即入选) |
| scouted | 68 | 网络蒸馏种子(`research/alpha2026_candidates.json` + `alpha_seeds_*.json`) |
| ledger | 55 | 手写研究轮的族(bab / fx_carry / capstone …) |

加第十个源的成本:一个 loader(`quant.alpha.library.load_*`,缺依赖 raise
ImportError 即可)或一个 JSON seam,catalog、API、前端全部自动收录。依赖判决也
记录在案:pandas-ta 在 numpy>=2 上依赖不可解析(已否决),ta 0.11 / tsfresh 0.21.2
实测兼容。

## 从目录到判决:两条 battery 管线

目录只是清单;判决来自既有的诚实漏斗(`vault.save_factor` →
`gate_vault_factor` → `run_experiment` 闸门 → ledger):

- **`research/library_battery.py`**(函数型指标池):IC 预筛(|IC|≥0.015@fwd5)后过闸;
  指标无先验方向,按样本内 IC 符号选向,所以 **n_trials = 2 x 池**——方向也是搜索,
  DSR 为整个搜索付费。`--market us.stock`(committed 基线)/ `cn.stock`(jqdata PIT,
  long-only + T+1/涨跌停约束,fornax 上跑)。
- **`research/seeds_battery.py`**(公式型种子池):公式自带方向,n_trials = 本轮
  扫描规模(扫 30 篇论文挑 3 条,为整个扫描-蒸馏付费)。

首轮判决与仓库既有定论逐位一致:US 大盘上 ta 77 指标 76 个连预筛都不过,唯一过筛的
keltner_channel_wband 裸 Sharpe 0.85 被 DSR@154 砍到 0.57 → REJECT;r2 种子三条全
REJECT,其中 10 日横截面趋势(+0.01)正好给 arXiv:2607.01550「短期趋势已死」盖章。
CN 轮(hs300+zz500 PIT,1840 名)更有意思:**39/77 过 IC 预筛**(IC 幅度最高 0.115,
证实 A 股才是价量指标的原生市场)**但过闸依然全 REJECT**——最好的 ATR/ADX 系
(long-only Sharpe 0.4-0.51)被无做空 + T+1/涨跌停 + DSR 联手拦下:**IC 有、书不赚**。
**目录的价值不在挖到金子,在于每一铲都有归档**——同方向的下一轮会被 family 累计
trials 诚实加价。

## 怎么看

Web 控制台 `/reports/factor-zoo`(因子库页):全量表逐列排序、搜索、来源/风格标签/
闸门状态筛选、200 行分页;`GET /api/reports/factor-catalog` 是同一份数据的 API 面。
所有读取离线走 committed 基线与 ledger,任何缺源降级 200。

实现:`src/quant/alpha/catalog.py`(纯函数,测试
`tests/test_alpha_catalog.py` 即 spec);battery 脚本在 `research/` 下。
