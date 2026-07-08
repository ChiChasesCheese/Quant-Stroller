# 因子库战役最终报告(2026-07-08,18 迭代,PR #143-#155 全部合入 main)

> 任务:全自动探索网络上可找到的所有因子,开源库接入为依赖,统一归档/归一化/tag,
> 跑 run_experiment 闸门进 ledger,前端全量展示。本文是战役收官报告;
> 沉淀版知识页见 `docs/deep/factor-catalog.md`,浏览入口是 web 控制台 `/reports/factor-zoo`。

## 一、建成的资产

### 统一因子目录(`quant.alpha.catalog`)

十个源归一成一个 `CatalogEntry` schema(id / family / 公式原文 / 机制 / 出处 /
license / 风格 tag),join committed ledger 按族给出诚实判决(与记分板同口径,
看穿 `vault_` 前缀)。**终态:全库 2325 个因子,tested 332,PASS 8。**

| origin | 数量 | 来路 |
|---|---|---|
| generator | 1118 | 自研机制族 x 窗口模板(含 pairwise 复合) |
| qlib_alpha360 / 158 | 360 / 158 | 隔离环境机器导出 JSON(`qlib_lab/scripts/export_expressions.py`),主环境零 pyqlib |
| tsfresh | 193 | **新依赖**(Blue Yonder,MIT):simple 计算器 x 参数网格,rolling(126) 真可算 |
| alpha191 / alpha101 | 191 / 101 | ta_cn(wukan1986,MIT) |
| ta | 77 | **新依赖**(bukosabino,MIT):函数 API 程序化枚举 |
| scouted | 68 | 网络蒸馏种子(alpha2026 65 + 本战役 arXiv r2 新增 3) |
| ledger / vault | 54 / 5 | 手写研究轮族 / qlib 挖矿幸存对象 |

依赖判决:pandas-ta 在 numpy>=2 依赖不可解析 → **否决**;ta 0.11、tsfresh 0.21.2 实测兼容进 `alphas` extra。

### 前端与 API

- `GET /api/reports/factor-catalog`:全量端点,任何缺源降级 200,`skipped_sources` 如实报告
- `/reports/factor-zoo` 因子库页:全量表逐列排序、搜索、来源/风格标签/闸门状态筛选、200 行分页、CSV 导出
- TS 类型经 OpenAPI 契约同步;前端 48 测试全绿

### 过闸基建

- `research/library_battery.py`:函数型指标池 battery(`--market us.stock|cn.stock`、`--pool ta|tsfresh`),
  流式(算一个→IC→闸→打印)+ 每 spec SIGALRM 墙钟超时;方向按样本内 IC 选 → **n_trials = 2x池**
- `research/seeds_battery.py`:公式型种子池,n_trials = 扫描规模(为整个扫描-蒸馏付费)
- `load_us_stock_panels` 补齐 high/low(全 OHLCV,clean 掩码跨字段一致)

## 二、闸门判决(282 个新 ledger 行,全部诚实付 DSR)

| battery | 数据 | 结果 |
|---|---|---|
| ta 77 @ US | committed 90 名基线 | 76/77 连 IC 预筛(\|IC\|≥0.015)不过;唯一过筛 keltner_wband 裸 0.85 → dsr 0.57 REJECT |
| ta 77 @ CN | hs300+zz500 PIT 1840 名(fornax) | **39/77 过预筛(IC 最高 ATR +0.115)但全 REJECT**——long-only+T+1/涨跌停+DSR@154 联手拦下 |
| arXiv r2 种子 3 | US 基线 | 全 REJECT(0.00/−0.33/+0.01;第三条给 arXiv:2607.01550「短期趋势已死」盖章) |
| tsfresh 193 @ US | US 基线 | 69 个 O(n²) 计算器 60s 超时如实 SKIP;9 过筛全 REJECT(最高裸 0.87 被 DSR@386 砍) |
| qlib158+LGBM | qlib_lab us_dev 74 票 | **挖矿闸即死**:LGBM 早停于第 1 轮,OOS rank_ic −0.0037 < 0.01,0/1 入库 |

**核心定论:公共价量因子库在 US 是信息为零,在 CN 是「IC 有、书不赚」——
横截面信息存在但被市场结构(无做空/T+1/涨跌停)+ 成本 + 多重检验税吃光。**
PASS 家底不变(既有 8 个:mvt/VRP overlay、high52w timing、risk_parity 等,
真 alpha 仍只有 fornax 侧的 zz1000 微盘月频 sleeve)。目录的价值在于每一铲都有归档:
同方向的后续研究会被 family 累计 trials 诚实加价,p-hacking 无处遁形。

## 三、工程教训(已进 memory / BACKLOG)

1. **fornax main 可能领先 origin**(routine 未回传提交)——绝不 force-push;
   独立分支 + `git worktree add ../quant_battery` 隔离部署。
2. **fornax 上 `import tsfresh` 挂起**(原因未查,不在借用机上钻兔子洞)→ 转本机跑。
3. **长池 battery 必须流式 + per-spec 超时**:tsfresh 的 approximate_entropy 系把
   「全池先算后闸」的首跑卡死 95 分钟;SIGALRM 墙钟让病态计算器如实 SKIP 不拖全场。
4. 新源接入成本 = 一个 loader(缺 extra 自动进 `skipped_sources`)或一个 JSON seam,
   目录/API/前端自动收录。

## 四、后续可拾起的线(BACKLOG 在册)

- scout r3+:等新论文发表,`alpha_seeds_*.json` 落盘即自动进目录,`seeds_battery` 幂等过闸
- tsfresh @ CN:1840 名 rolling-apply 不可行,需向量化重构后再上
- CN qlib 挖矿:常驻 routine 的 `alpha_pipeline` 线(勿撞车)
- tsfresh combiner(多输出)族、per-factor 精确判决徽章(现为族级 join)

## 五、PR 清单

#143 catalog+API+前端页 · #144 qlib 表达式+ta 依赖 · #145 ta US battery+基线全 OHLCV ·
#146 arXiv r2 种子 · #147 battery CN 泛化 · #148 前端分页 · #150 docs 页 ·
#151 vault 源 · #152 CN 判决归档 · #153 CSV 导出+docs · #154 battery 流式化 ·
#155 tsfresh 判决+qlib158 判决(#149 tsfresh 源接入)。全部 rebase-merge,CI 全绿。
