# Backlog 优先级队列 —— 已退役,迁移基线快照(2026-07-13)

> **本页已退役**:开放票的唯一事实来源自 2026-07-13 起是 **beads 票据库**——接活第一步
> `bd ready --json`,认领 `bd update <id> --claim`(纪律五条见 CLAUDE.md「Backlog 票据系统」)。
> 下文保留为**迁移基线快照**:P0-P2 全部 52 张已按此表导入 bd(P3 依 Yegge 纪律不迁,
> 见 `research/BACKLOG_OF_BACKLOG.md`),票号对照见下表。审计镜像:`research/backlog/tickets.jsonl`。

## 迁移票号对照(P0 + P1)

| bd 票号 | 票 | 级 | 迁移时状态 |
|---|---|---|---|
| `qs-cj7` | CN 商品期货 carry 二轮 | P0 | ready |
| `qs-9zt` | IF/IC 期指对冲腿 → A股市场中性 L/S | P0 | ready |
| `qs-eeg` | 契约 timezone 两端强制 | P0 | ready |
| `qs-gg8` | video-insights 膨胀 bug | P0 | ready |
| `qs-n02` | CN PEAD guidance 硬化/部署 | P0 | claimed → PR#187 |
| `qs-pkp` | industry_pit 中性化 + is_st 过滤 | P1 | ready |
| `qs-v0j` | CN 期权波动轴 OptionVolProvider | P1 | ready |
| `qs-oqi` | overlay benchmark 闸 | P1 | ready |
| `qs-1xb` | zoo battery 接 run_queue + Prefect | P1 | ready |
| `qs-f99` | scheduler 巡检 flow + 告警必达 | P1 | ready |
| `qs-j2n` | 纸面对账续期(jqdata 刷新) | P1 | ready |
| `qs-y58` | EODHD 升档决策 | P1 | ready |
| `qs-m2w` | crypto funding-rate carry | P1 | ready |
| `qs-d9h` | 北向个股持股 panel | P1 | ready |
| `qs-ccn` | 基线篮子扩容 90→PIT 全集 | P1 | claimed → PR#204 |

(P2 共 37 张,票号见 `bd list -l module:<名>` 或 tickets.jsonl。)

---

以下为 2026-07-13 grooming 轮的原始快照(历史记录,不再维护):

> **排序原则**:propshop AUM < $0.5M —— ①部署阻塞/最强 lead 优先;②数据/工程卫生(会腐烂的)
> 次之;③"惠及所有因子"的质量件再次;④新数据轴/探索殿后。成本模型与最小手数永不放宽。

## P0 —— 下一个 session 就该拿

| # | 票 | 模块文件 | 为什么是 P0 | 验收 | 状态 |
|---|---|---|---|---|---|
| 1 | **CN 商品期货 carry 二轮** | [strategy-research.md](strategy-research.md) | 现役最接近过闸的 lead(一轮 DSR 0.92<0.95,毛 Sharpe 0.99@5bps);三条合法路径已预注册:①9999 指数历史前推 ②carry 换 OI 加权远月斜率 ③月内 tranche 化(复用 `timing_luck`)。**不许参数扫描凑闸** | DSR≥0.95 且 OOS Sharpe≥0.5 net | open;数据就绪(fornax `cn_futures` 已接 `quant.data.crossasset`) |
| 2 | **IF/IC 股指期货对冲腿 → 可部署 A股市场中性 L/S** | [strategy-research.md](strategy-research.md) | 解部署阻塞:guidance-PEAD 多头 + 期指空头是"最终形态"判决指定的下一步;期货 panel 已通(crossasset) | 对冲版过双闸 + `trade_mode` 合法(`hedge_cols` 豁免期指腿) | open;与 PR #187 部分重叠,动手前先读该 PR 范围 |
| 3 | **契约 timezone 两端强制** | [data.md](data.md) | 2026-07-13 立项的工程票,0.2 后审出;验收清晰、文件域小,适合单 session 垂直切片 | 契约扫描抓出注入的 tz 违约样本;intraday 入口拒 naive 且有回归钉 | open |
| 4 | **video-insights 全量重拉膨胀 bug** | [data.md](data.md) | 小票(≤半天):不修则任何人缺省参数跑一次 `quant video-insights` 就把洞见文件炸到 37k 行;修复方向票面已写明 | 缺省参数重跑不再重复落历史视频;有回归测试 | open |
| 5 | **CN PEAD guidance 硬化/部署** | [strategy-research.md](strategy-research.md) | 全 session 最强信号(复合 0.52 / dsr_prob 0.82);硬化三问(真 SUE/event-time/衰减)已在分支跑完待折回 | 中等 n_trials 下仍 PASS → 走 promote + PaperTrack | **claimed(PR #187 in-flight)**——除非停滞 >2 周,勿开平行实现 |

## P1 —— 高价值,不阻塞部署

- **industry_pit 行业中性化 + is_st 过滤**([strategy-research.md](strategy-research.md)):惠及所有 CN 因子的质量件;fornax 数据现成,`market_exposures` 的 sector 通道已在(US 侧已接线,CN 侧换数据源即可)。
- **CN 期权波动轴**([strategy-research.md](strategy-research.md)):`crossasset` 已有 ATM IV 反推;接成 `OptionVolProvider` → CN VRP/put-call/偏度 alpha。
- **overlay benchmark 闸**([experiment.md](experiment.md) follow-up ①):`run_experiment(benchmark=)`,overlay 层按"vs 裸 benchmark 净增益"判而非 vs 零;52wh-vs-MA200 预声明守门是手工原型。
- **zoo battery 接 run_queue + Prefect flow 化**([experiment.md](experiment.md) 剩余 a/b):292 因子链迁 `AlphaDef`+`run_queue(n_jobs=)`;验收=并行与串行 verdict 逐位一致。
- **scheduler 巡检 flow + routine 告警必达**([data.md](data.md) / [deployment.md](deployment.md)):`daily.py` 至今只有 ingest→signal→paper-order,没有 health/reconcile task;配套"任一 routine 失败 24h 内可见"。
- **纸面对账续期(刷新 fornax jqdata)**([deployment.md](deployment.md)):数据止于 2026-06-26,越拖断层越长,是时间腐烂件。
- **EODHD 升档决策**([data.md](data.md)):All-In-One $99 买 1 个月拉 earnings 日历/基本面→真 US SUE;PEAD 从 A股扩美股的燃料。key 属 Tianqu He 账户,升档先打招呼。
- **crypto funding-rate carry**([strategy-research.md](strategy-research.md)):数据零成本(ccxt OKX);做空溢价型→严格限权卫星,验收 OOS Sharpe≥0.5 net。
- **北向个股持股 panel**([data.md](data.md)):市场级已拉;个股维度需查对 akshare 1.18 新函数名 + 长 scrape。
- **基线篮子扩容 90→PIT 全集**:**claimed(PR #204 draft)**。

## P2 —— 机会型/条件触发(动手前先看触发条件)

- fornax crossasset 剩余四项(vol surface/非美归因/member_rank/productionize)——[data.md](data.md)
- 风控网关 follow-up(时钟注入+跨进程速率)、危机成本压力档、TCA 闭环、订单状态机——[risk.md](risk.md) / [deployment.md](deployment.md)
- 成交时点敏感性、MC 报告层、plateau 指标、walk-forward 模式、incubation→reconcile 常态化——[experiment.md](experiment.md)
- 情绪因子层、慢快分层(依赖 R2)、R2 intraday、US extended hours、商品 carry sleeve(US)、国际/EM 质量、expiry-day 日内、指数纳入/剔除事件流——[strategy-research.md](strategy-research.md) / [data.md](data.md) / [experiment.md](experiment.md)
- Scout 洞见层 follow-ups(新 fetcher/LLM 蒸馏环/行动闭环/RD-Agent 评估)、scout 种子 r3+(常驻)——[web.md](web.md)
- family 别名卫生、ledger/vault/insights 引用完整性(docsgov 未覆盖的三库互指)——[experiment.md](experiment.md)
- delta-Sharpe 增量持仓决策——[portfolio.md](portfolio.md);混合市场 book(用户裁定入册不开工)——[experiment.md](experiment.md)
- market yaml schema 校验、who_knows_what 采集、市场体检指标轴、Micro 期货、Solana meme-coin、Polymarket 细数据(用户已裁定:常驻录制/回填现在都不搞)——[data.md](data.md)
- label concurrency / sequential bootstrap(**条件票**:ML labeling 线开启才激活)——[experiment.md](experiment.md)

## P3 —— 冻结/评估型(有明确触发条件才动)

- `research/BACKLOG_OF_BACKLOG.md` 全部 9 条(系统级能力候选):其中 #6 云迁移、#7 网格调度、#9 loader 框架已显式裁定"暂不投入";#3 分布式计算等到真卡单机算力才评估。
- Deferred specs(data-lab 服务端虚拟模式、IntradayStore 数据集、marimo)——各自触发条件写在 [web.md](web.md)。

## 本轮(2026-07-13)关闭/修正的票

- ✅ **前置风控网关三查** → 已落地 main(`src/quant/execution/risk.py`:price_band/rate window/max_position;spec `docs/superpowers/specs/2026-07-11-pretrade-risk-gateway-design.md`)——risk.md 已改 `[x]`。
- ✅ **VIX 期限结构 vol-carry(vol_carry_ts)** → REJECT(PR #197:headline Sharpe −1.22,worst fold −2.13;分支即档案)——strategy-research.md 已改 `[x]`。
- ✅ **跨轮数据持久化·低频** → 方案三次演进后由 `.baseline_cache/` + EODHD 唯一源正式取代,票面 2026-07-11 核查注已宣布关闭——data.md 已改 `[x]`。
