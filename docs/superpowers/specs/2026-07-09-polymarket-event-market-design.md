# Polymarket 事件市场接入 — 设计 PRD（Phase 0 + Phase 1）

日期：2026-07-09。状态：已评审的设计，实现计划见
`docs/superpowers/plans/2026-07-09-polymarket-phase0-phase1.md`。

## 0. 一句话

把 Polymarket（全球最大预测市场，二元事件合约，价格=隐含概率）作为一个**新数据族 +
新市场前缀**接入框架：Phase 0 用零基建研究脚本给三个预注册问题出判决，Phase 1 落地
A 档数据层（L0 归档 / L1 source / L2 事件面板 / 成本表 / 事件评估模块）。**Broker 与
B/C 档（跨所套利、做市）显式出界**，等 Phase 0/1 判决后单开 spec。

## 1. 背景与市场事实（2026-07-09 实测 + 检索核实）

- **机制**：CLOB 连续交易，YES/NO token ∈ [0,1] USDC，可随时平仓（主流盈利方式是
  路径交易/做市/套利，不是持有到结算）；到期强制归 0/1（类似钉死的数字期权）。
  国际版 UMA oracle 结算。
- **两个隔离池**：国际版（无 KYC、深流动性、美国 IP 封锁）与美版 QCX LLC（CFTC DCM、
  全 KYC、8 州禁、浅）**订单簿独立、费率不同**。本设计只接国际版**数据**（公开 API
  全球可读）；执行池选择是合规决策，出界。
- **费率（2026-03 V2，还在变 → 必须数据化不许硬编码）**：maker 永远 0 + 返佣；taker
  按品类 0.75%（体育）–1.80%（crypto），50¢ 处峰值向两端递减；**geopolitics 全免**。
- **API（一手实测 2026-07-09，fixture 已录）**：
  - Gamma `https://gamma-api.polymarket.com/markets`：分页元数据（slug、conditionId、
    `clobTokenIds`（JSON 字符串数组）、outcomes/outcomePrices、volumeNum、endDate、
    closed、description=结算规则全文、events→父事件/tags）。
  - CLOB `https://clob.polymarket.com/prices-history?market=<token_id>`：
    **resolved 市场只认 `interval=max`**（fidelity=720 → 614 点 12h 间隔全史；
    fidelity=1440 → 日频；`startTs/endTs` 对 resolved 返回空——比网传"12h 粒度限制"
    更精确的契约）；**active 市场 `startTs/endTs` + 细 fidelity 可用**（1h 实测 OK）。
  - 推论：**细粒度历史不可回填，只能前向归档**（与 intraday 层同一教训）→ L0 归档器
    要尽早启动；resolved 全史 12h 粒度对 Phase 0（校准/慢路径/保险腿）足够。
- **Alpha 面（文献）**：favorite-longshot bias（低价 token 系统性负收益——但方向在
  不同品类/期限上证据不一，必须自测）；概率路径动量/均值回复；跨所价差；做市返佣。
  对冲用法：A 股指数市场**不存在**（实测），中国尾部只有台海/中美冲突（3.85–11.5%
  隐含、恰在免费 geopolitics 档）与 China GDP 分桶可作间接代理；Fed 市场极深但被
  CME FedWatch 盯平，优势是可及性+payoff 形状，不是便宜。

## 2. 范围

**In**：Phase 0 研究判决 + Phase 1 A 档数据层（日频/12h 慢路径与终端策略的全部数据
与评估基建）。**Out**：broker/下单（Phase 2，届时首选 PMXT/py-clob-client 薄
adapter）、B 档跨所套利扫描器、C 档做市、美版池、WebSocket 实时流、NautilusEngine
事件合约 instrument 映射（执行闸暂用"taker 费+点差保守上界"替代）。

## 3. 架构决策（D1–D7）

**D1 · 独立薄 adapter，不走 OpenBBSource，不引新依赖。**
2026-07-09 架构裁定（`research/openbb-source-ticket` 分支）要求新 vendor 第一选项 =
`OpenBBSource(provider=...)`。**实测 OpenBB 无 Polymarket provider**（只有 Workspace
可视化 widget 与 sentiment 社区提案）→ 第一选项落空，按裁定精神取"最薄采集层"：
`requests` 直打 Gamma/CLOB（零新依赖），正确性重活（校准、PIT、对账）照旧归我们。
PMXT（预测市场的 CCXT）价值在交易层，Phase 2 再评估，数据层不引。

**D2 · Symbol 与数据族。** 新市场前缀 `polymarket.binary.<gamma-slug>`（例：
`polymarket.binary.fed-decision-in-july-825`）。bars 语义 = **YES token 概率**
（close ∈ [0,1]，NO = 1−close 不另设 symbol）；多结果事件 = 每个成员二元市场一个
symbol。新包 `quant.data.polymarket/`（镜像 `quant.data.macro/` 的族结构）：
`api.py`（HTTP 客户端）、`source.py`（`PolymarketSource(DataSource)`）、`fees.py`、
`lake.py`（L0 唯一 reader）、`panel.py`（L2 事件面板）。

**D3 · L0 归档。** `scripts/polymarket_archive.py` 镜像 `eodhd_archive.py`：
`markets` 层（Gamma 全量元数据含结算规则文本，增量刷新）+ `prices` 层（active 用
细 fidelity 前向攒、resolved 用 interval=max 拉全史后**永久冻结**）。根
`$QUANT_LAKE_ROOT/raw/polymarket/`（fornax `~/workspace/zc/data_lake`）。层纪律：
reader 只在 `quant.data.polymarket.lake`，兼容 `test_layer_discipline.py` 的 AST 扫描。

**D4 · 取数契约（钉进测试；随实现在真实数据上又修了四条,2026-07-10 终版）。**
① `/prices-history` **永远 `interval=max`**——resolved 的 `startTs/endTs` 返回空、显式窗
有最大跨度限制（"interval is too long"）；② interval=max 在细 fidelity 下只回最近窗
（fid=60 ≈ 30 天）→ 细数据只能前向累积；③ Gamma `?slug=` 默认只匹配 active，resolved
必须补 `closed=true` 重查；④ Gamma 每页上限 100（大 limit 静默截断）且 **offset 上限
≈2000（offset=2100 → 422）**→ 深度翻页用 `volume_num_max` 游标降档
（`fetch_markets_by_volume`，band 内 ≤5 页浅 offset）；⑤ vendor 深分页偶发 500 →
api 层统一指数退避重试（5xx/429/连接错）。fixture = 真实录制报文
（`tests/fixtures/polymarket/`，2026-07-09 录），测试零网络。
**鉴权事实（2026-07-09 核实,官方文档）**：Gamma/Data API 与 CLOB 全部读端点（orderbook/
prices/prices-history）**完全无鉴权**；L1（钱包签名）/L2（API key）只管下单与私有读
（自己的 orders/trades）→ **注册账号拿 key 不解锁更细历史**，key 是 Phase 2 交易才需要的。
**细粒度历史的场外解法（Q2 出结构时按序启用）**：① **链上重建（首选,准免费）**——每笔成交
= Polygon CTF Exchange 的 `OrderFilled` 事件，开源 `poly_data` 经 Envio HyperSync 流式回填
（免费 token,免费档限速,回填数小时~数天）；注意 2026-04-28 合约迁移,开箱只覆盖 v2
（≈2026-04 起）,更早需另扫 v1 合约地址（链上日志永在,工程量中等）；② Dune/Bitquery 解码表
SQL；③ 付费 vendor（polymarketdata.co 分钟级+L2 book 自 2025-08；PMData/Telonex tick 级
parquet）；④ 学术 Polymarket-v1 数据集（arXiv 2606.04217）。
**关键 nuance：链上只有成交,没有订单簿**（挂单/深度不上链）→ 历史 book 只能来自付费 vendor
或**自己长驻录制**。细数据终态是双组件：HyperSync 回填 trades（离线批）+ fornax 常驻 daemon
录 WS market channel + REST `/book`（均免费无鉴权,archiver 的 `--loop`/WS tier,开始越早存量
越厚）。PMData 免费试用已注册（15 日归档 + 1000 单市场下载/月,parquet;key 进 `.env`）——
定位=备选 L0 feed + 自建管道的**对账第二源**,架构不押试用限额。

**D5 · 评估双轨。** ①**路径策略**（概率路径动量/MR 等）走现有
`run_experiment(market="polymarket.binary")` —— yaml `calendar: 24x7` 给 365 年化，
ledger/累计 DSR/stack 纪律全继承。②**终端/事件策略**（longshot 收割、保险腿）走新
`quant.experiment.events`：calibration 表、Brier、per-event 费后 P&L、Kelly。保险腿
`stack=overlay`，验收是组合层 Δ（对齐 BACKLOG「overlay benchmark 闸」follow-up 的
方向），**不是自身 Sharpe**。

**D6 · 成本即数据。** `config/markets/polymarket_binary.yaml`：24x7 日历、T+0、
`allow_short: true`（买 NO≡空 YES）、fees 默认档 + `category_fees:` 品类表
（2026-03 V2：crypto 180 / economics 150 / mentions 156 / culture·weather 125 /
finance·politics·tech 100 / sports 75 / geopolitics 0 bps taker，maker 0）。
`fees.taker_fee_bps(category)` 读 yaml。费率年内已两改 → 改表不改码。

**D7 · 存储边界。** 几千个短命 symbol 不进 `market_data/` 提交基线（违反"基线=长期
复用资产"）；L0 归档在 fornax lake，本地研究走 `research/data_cache/`（已 gitignore
先例）+ recorded fixtures 进 git 供测试。DuckDB/CsvBarStore 照常可作 `load_bars`
的 cache（BarStore 协议无改动）。

## 4. Phase 0 预注册研究问题（判决规则先写死）

数据：Gamma 全量 resolved 二元市场（分页抓取）+ CLOB interval=max 12h 价格。脚本
`research/polymarket_phase0.py`，纯计算逻辑全部来自已测试的 `quant.experiment.events`。

- **Q1 费后 longshot/favorite 边际（n_trials=2 预注册：favorite 侧、longshot 侧）**：
  按品类分桶校准表 + "买入价格带 [a,b) 持有到结算"的费后 per-event 收益分布。
  判决：某品类净期望收益 > 0 且 bootstrap 95% CI 下界 > 0 → 该品类进 Phase 1 策略线；
  全灭 → Polymarket 只保留 overlay/保险腿与数据层，alpha 线关闭。
- **Q2 概率路径可预测性（诊断,不出可部署结论）**：12h 网格上 lag-k 自相关 +
  横截面动量/反转分层收益（毛+净）。判决：|t|≥3 的稳定结构 → 细数据归档升优先级
  （买第三方 or 提早启动 archiver prices 层）；无结构 → archiver 仍启动但降频。
- **Q3 尾部保险篮子定价（overlay 成本核算,非 alpha 断言）**：滚动"每月 X bps 预算
  买台海+China GDP 尾桶+Fed 意外"组合的历史年化保费与赔付分布，对照 zz1000 sleeve
  净值回撤月份（`research/paper_track` 已有）。产出保费/覆盖率数字进 note，供组合层
  决策；不做 gate 断言。

Ledger 纪律：Q1 过 `run_experiment` 风格记账（family=`pm_longshot`,
n_trials 诚实计 2）；Q2/Q3 是诊断/核算，进 note 不进 ledger。

## 5. Phase 1 交付物（A 档全栈,以 Phase 0 存活面裁剪）

`quant.experiment.events`（Phase 0 已建）+ `api.py`（Phase 0 已建）+
`polymarket_binary.yaml` + `fees.py` + `PolymarketSource`（日频 bars,volume=0 caveat
文档化）+ registry 接线（`quant ingest -s polymarket.binary.<slug>` 可用）+
`scripts/polymarket_archive.py` + `lake.py` reader + `panel.py` 事件面板
（close ∈ [0,1] + members 掩码 = alive ∧ liquidity 阈值,兼容 `UniversePanel` 用法）。

## 6. 阻塞检查（2026-07-09,动手前纪律）

- `git fetch` + `gh pr list` + 全分支 grep：**全仓库（main + 20 个在飞分支）零
  polymarket/预测市场既有工作,无撞车**。开放 PR（#168/#177）均为无关研究 REJECT 草稿。
- `research/openbb-source-ticket` 分支的「新 vendor 默认 OpenBBSource」裁定：已按 D1
  合规处理（provider 不存在,第一选项落空,取其"最薄采集层"精神）。
- backlog 拆分(`research/backlog/` 按模块分文件)**已落 main**(核查时本地主 checkout
  落后于 origin)：本设计已按新结构登记——工程票进 `research/backlog/data.md`(紧跟
  OpenBBSource 裁定条目)、研究三问进 `research/backlog/strategy-research.md`「预测市场」
  小节,判决跑完两边同步回写。
- 依赖树：零新增（requests/pandas 均已有）。层纪律 CI、ledger 完整性 CI、mypy
  strict、ruff 全部适用,计划内每任务都有对应关卡。

## 7. 验收标准

1. Phase 0：三个问题各有带数字的判决写进 `research/polymarket_phase0.md`,Q1 进
   ledger（诚实 n_trials=2）。
2. Phase 1：`uv run pytest`（含新增 TDD 行为测试,零网络）/ `ruff` / `mypy src` 全绿；
   `quant ingest -s polymarket.binary.<slug> --start ...` 在联网环境实拉成功；
   archiver 在 fornax 空跑一轮产出 `raw/polymarket/` 两层结构。
3. 文档：本 spec + 计划 + BACKLOG 模块小节（含判决回写位）。
