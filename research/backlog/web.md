# 应用/前端 Backlog(web 研究台)

> **⚠ 开放票已迁 beads(2026-07-13)**:接活用 `bd ready --json`,本文件此后只存叙事
> 档案/历史判决,**禁增 `- [ ]` 任务票**(纪律见 CLAUDE.md「Backlog 票据系统」)。

> 索引:[research/backlog/README.md](README.md) · 对应代码:`src/quant/web/` + `frontend/` ·
> 对应测试:`tests/web/*.py` + `frontend/src/**/*.test.tsx` ·
> `pytest tests/web/` + `cd frontend && npm test`

### 🖥️ 模块 · 应用/前端(web 研究台)

- [x] **~~A · React 外壳 + FastAPI + 因子实验室页~~ → 已落地(PR #128,2026-07-07)**:三层一缝——
  React(TanStack Query,参数驱动 refetch)→ FastAPI(`src/quant/web/`,`[web]` extra)→
  `quant.reports`(UI 无关纯报表模块,`quant.app.views` 迁来,Streamlit/CLI/web 三方共用)→
  committed `market_data/` 基线(离线)。Pydantic → OpenAPI → 生成 TS 类型保证前后端契约诚实。
  首个报表页(因子风险实验室)打通全链路。**Web 控制台自此是主研究界面**,Streamlit 仪表盘降级
  为 legacy 备用。
  > 核查(2026-07-08):`src/quant/web/routers/reports.py` 的 `GET /factor-lab` 端点在、
  `frontend/src/reports/factor-lab/` 页面在——三层一缝的骨架确认仍是当前架构基础,未见回退。
- [x] **~~全部 Streamlit 报表 tab 迁移~~ → 已落地(PR #136,2026-07-08)**:七个报表页(行情回测与
  数据健康/因子风险实验室/信号集成优化器/研究记分板(按 stack 分段)/宏观层/研究结论/更新日志)+
  registry 导航,全部离线跑在 committed 基线上——Streamlit 端能看到的内容,Web 控制台现已全覆盖。
  > 核查(2026-07-08):七个路由器全部确认存在——`market.py`(`/market/backtest`+`/market/health`,
  行情+数据健康合一页)、`reports.py`(`/factor-lab`)、`ensemble.py`(`/ensemble`)、
  `scoreboard.py`(`/scoreboard`)、`macro.py`(`/macro`)、`pages.py`(`/findings`+`/changelog`)。
  `frontend/src/reports/registry.tsx` 九项导航条目(七个原迁移页 + 后续新增的 factor-zoo/insights,
  见下方两条独立票)。
- [x] **~~C · 架构/API 文档浏览器~~ → 已落地(PR #135,2026-07-08)**:按原计划全现成件组装、零自研——① `scalar-fastapi` 挂 `/api/docs`(默认 Swagger/Redoc 关停,单一正典文档面;`include_in_schema=False` 保 TS 契约零漂移);② `mkdocstrings[python]`(griffe 静态分析零 import)出 `docs/reference/api.md`(四大 ABC + `run_experiment` + `quant.reports`);③ `docs/architecture/module-graph.md` 模块图(边从真实 import 导出的 tier 级 mermaid + 源码链接表,手工维护,L0 硬规则仍归 `test_layer_discipline.py`);④ A 外壳新增"架构"页(Scalar iframe + 文档站/模块图/DeepWiki 链接卡)。验收全过:try-it + drill-down 可用、strict 绿、`schema.d.ts` 零漂移。选型依据:`docs/engineer/web-console-benchmarks.md`。
  > 核查(2026-07-08):`src/quant/web/app.py` 确认挂 `/api/docs`(scalar_fastapi,`include_in_schema=False`);
  `docs/architecture/module-graph.md`、`docs/reference/api.md`、`docs/engineer/web-console-benchmarks.md`
  三个文档文件均在;`frontend/src/architecture/` 页面目录在,`/architecture` 路由已注册。
- [x] **~~B · 数据探索工作台~~ → 已落地(PR #137 + #138 vite es2022 修复,2026-07-08,spec `docs/superpowers/specs/2026-07-08-data-lab-design.md`)**:用户裁定 **Perspective 客户端模式**(后端切片返 Arrow IPC,浏览器 WASM pivot;不引 perspective-python)+ 数据访问 = **fornax 只读数据 API**(同一 FastAPI,catalog 端点按 host 如实报可用性——本地 bars/macro、fornax 上 lake/jqdata 面板亮起,部署验证就是 curl catalog)。落地:`/api/data/{catalog,symbols,bars/json}`(JSON 入 OpenAPI 契约)+ `/api/data/{bars,panel,macro}`(Arrow,`include_in_schema=False` 防契约震荡);**硬 bound = 日期窗必填 + codes≤100 + 窗≤1830 天(422 带原因)**,"大面板不整份进浏览器"由此保证;端点只走 store 直读(`CsvBarStore.read_bars`/`MacroStore.read`),**绝不触发 cache-first 网络拉取**。前端:数据工作台页(picker+symbol 搜索+日期窗+Perspective)+ K 线页(lightweight-charts v5)。**WASM 集成结论**:Perspective 3.8 的 `*.inline.js`(base64 内嵌 WASM)+ vite `build.target: es2022`(inline 构建用 top-level await)即零插件跑通,无需 CDN 兜底。**Follow-up(未做)**:服务端虚拟模式(perspective-python WS,>100 名交互需求出现再做)、IntradayStore 数据集(等 R2)、marimo ad-hoc 侧。
  > 核查(2026-07-08):`src/quant/web/routers/data.py` 六端点全在(`/catalog`、`/symbols`、`/panel`、
  `/macro`、`/bars`、`/bars/json`);`frontend/src/data-lab/`(`DataLabPage.tsx`+`PerspectiveViewer.tsx`)
  和 `CandlePage.tsx`(klinecharts,注:实测已用 `klinecharts` 库而非票面写的
  "lightweight-charts",落地时选型换了库但功能等价,不算未完成)均在,`/data` 与 `/data/candles`
  路由已注册。三个 Follow-up(服务端虚拟模式/IntradayStore 数据集/marimo)未见任何后续实现,**仍
  未做,保留**——均是明确的"等触发条件出现再做",不算过期。
- [x] **~~统一因子目录(catalog)+ 因子库页~~ → 已落地(PR #143/#144,2026-07-08,因子库战役迭代 1-2)**:
  `quant.alpha.catalog` 把所有因子源归一成一个 `CatalogEntry` schema(id/族/公式/出处/license/风格
  tag,确定性 `style_tags` 关键词分面)+ join committed ledger 最优 run 给诚实 per-factor 判决;
  `GET /api/reports/factor-catalog`(任何缺源降级 200,`skipped_sources` 如实报)+ 前端 `/reports/factor-zoo`
  全量表(逐列排序/搜索/来源/标签/状态筛选)。**源(2026-07-08 全亮 2125 条)**:generator 1118 +
  qlib158/360 = 518(`qlib_lab/scripts/export_expressions.py` 隔离环境机器导出 JSON seam,pyqlib
  仍零 import 主环境)+ GTJA191 + WQ101(ta_cn)+ **ta 库 77**(bukosabino,MIT,新依赖进 `alphas`
  extra;pandas-ta 因 numpy2 依赖不可解析否决)+ scouted 65 + ledger 手写族 55。
  **ta 池过闸 battery(迭代 3,2026-07-08,`research/library_battery.py`)**:77 指标 → committed US
  基线(90 名,full OHLCV——`load_us_stock_panels` 本轮补齐 high/low)→ IC 预筛(|IC|≥0.015@fwd5,
  方向按 IC 符号选,n_trials=2x77=154 为整个指标x方向搜索付费)→ 仅 1 过筛
  (keltner_channel_wband,IC +0.021)→ 过闸 **REJECT**(裸 Sharpe 0.85,dsr_prob 0.57 被 DSR@154
  砍)。76/77 连预筛都不过——与"纯价量在美股大盘 IC≈0"的既有定论逐位一致,判决已归档 ledger。
  **scout 种子 r2 轮(迭代 4,2026-07-08,`research/alpha_seeds_r2.json` + `research/seeds_battery.py`)**:
  实时 arXiv 扫 30 篇 2026-07 论文,蒸馏 3 条净新公式(variance-ratio 多记忆 arXiv:2607.03858 /
  流动性恶化动量 arXiv:2607.01377 / 10d XS 趋势验死 arXiv:2607.01550),全过编译闸(负 shift 前视拒绝)→
  US 基线过闸(n_trials=30 为整个扫描-蒸馏付费)→ **全 REJECT(0.00/−0.33/+0.01)**——第三条正好
  给论文"短期趋势已死"盖章。exp_id 前缀 sdbat 与 fornax aq_* 空间隔离,不抢 PIT 宽截面重跑。
  catalog 支持多种子文件(`alpha_seeds_*.json` glob 自动收录)。
  **CN battery(迭代 6-10,2026-07-08,fornax 隔离 worktree)**:同一 ta 77 池上 hs300+zz500
  PIT(1840 名,2010→2026,long-only+MarketStructure)——**39/77 过 IC 预筛(US 仅 1/77,
  证实 A股是价量指标原生市场;IC 幅度 0.017-0.115)但 39 个过闸全 REJECT**:最好 ATR
  (IC +0.115/Sharpe +0.51)、ADX 系(0.40-0.49),被 long-only+T+1/涨跌停+DSR@154 联手拦下。
  定论:**IC 有、书不赚**——横截面信息存在但转不成可交易超额,与 alpha-zoo 中大盘"死于 2017"
  同构。39 行判决 parquet 已回传 committed ledger。部署教训:fornax main 领先 origin(routine
  未回传提交)时**不 force-push**,独立分支 + `git worktree add ../quant_battery` 隔离跑。
  tsfresh 池已加 `--pool tsfresh`(rolling-apply 慢,fornax tmux 长跑)。
  **Follow-ups**:[x] ~~catalog 收录 vault~~(#151,committed research/vault 5 个 qlib 因子已现身)
  [x] ~~battery 上 CN~~(见上)[x] ~~tsfresh battery~~(2026-07-08 本机流式跑完:193 specs,69 个 O(n^2) 病态计算器每 spec 60s 墙钟如实超时 SKIP(approximate_entropy/change_quantiles 系),9 过 IC 预筛全 REJECT(最高裸 0.87 被 DSR@386 砍;fornax 上 import tsfresh 挂起改本机跑);battery 已流式化+per-spec 超时)[x] ~~qlib158 实算~~(2026-07-08 本机 qlab mine us_dev_alpha158_lgb:LGBM 早停于第 1 轮(验证集零改善),test rank_ic=-0.0037<0.01 挖矿闸,0/1 入库——Alpha158+LGBM 在美股大盘 OOS 预测力为零,与全战役 US 价量判决一致)[ ] scout 种子 r3+(每轮 arXiv/SSRN 新扫,同 schema 落
  `alpha_seeds_*.json`,seeds_battery 幂等过闸)。
  > 核查(2026-07-08):`src/quant/web/routers/factor_catalog.py` 的 `GET /factor-catalog` 端点、
  `frontend/src/reports/factor-zoo/` 页面均确认存在。四个已勾选的 Follow-up 子项(vault 收录/CN
  battery/tsfresh battery/qlib158 实算)标注属实,与后续提交(`33df09d` qlib 表达式集、
  `35617f1` catalog 收录 vault、`4b3e457` qlib158+LGBM 实算判决、`4d145eb` tsfresh battery 归档)
  逐一对得上。**唯一仍开放的子项 `scout 种子 r3+` 核查确认仍未做**——`research/` 下只有
  `alpha_seeds_r2.json`,无 r3 文件;此项按设计是"每轮新扫"的常驻性任务,不存在"完成"状态,
  **保留未做**。
  **另注**:本节写于 2026-07-08 当天,此后(2026-07-08 晚~07-09)又新增了因子库页 CSV 下载
  (`6accfc6`)、因子库页客户端分页(`08dce7b`)、因子目录持久化快照物化到磁盘(`5b6bd24`)—— 这些
  是本条目完成之后的**后续增量迭代**,不是本条目遗漏的 follow-up,不需要补记在这里。

- [~] **Scout 洞见层(2026-07-08 落地 v1,进行中)**:`quant.scout.insights` 把「edge 在哪找」的
  方法论编码成六档定价(tier1 数据轴/容量角落/结构窗口、tier2 谁知道什么/执行层、tier3 公式空间=
  存档档,282 判决实证公式空间已死)——自动洞见(`quant insights` CLI,live arXiv/GitHub 按关键词
  分档,按日归档 `research/insights/YYYY-MM-DD.json` 幂等)+ curated 洞见(`post_insight`,agent 轮
  蒸馏写同一存储)→ `/api/reports/insights` → web「Scout 洞见」页(方法论卡 + 按日按档检查)。
  首日实测:31 auto(tier1=4/tier2=3/tier3=24)+ 4 curated。
  > 核查(2026-07-08):`src/quant/web/routers/insights.py` 的 `GET /insights` 端点、
  `frontend/src/reports/insights/` 页面均确认存在,`registry.tsx` 已把「Scout 洞见」纳入九项导航。
  这条本身写的是 `[~]`(进行中),状态定性准确——骨架已上线但下面四个 Follow-up 里三个仍开放,
  维持 `[~]` 不改。
  **Follow-ups(逐步放大)**:[x] ~~cron/routine~~(2026-07-09 cloud routine `daily-scout-insights`
  每日 01:30 UTC 直推 main,数据区直推纪律见 research/README.md)[ ] 新侦察源:Semantic Scholar/
  OpenAlex 引文图 fetcher(被引速度=「谁在用」代理,比关键词晚衰减)、交易所/监管公告 RSS(结构
  窗口档)、招聘 JD 数据源关键词(谁知道什么档)、HF datasets 新金融数据集(数据轴档)——每源一个
  fetcher 进 `quant.scout.sources`,分档器自动定价 [ ] LLM 蒸馏环:auto tier1/2 条目定期喂 agent
  轮产 curated [ ] 洞见→行动闭环:curated 带「下一步」字段联动 BACKLOG 票。
  > 核查(2026-07-08):`[x] cron/routine` 核实属实——`research/README.md:46` 确认
  `daily-scout-insights` cloud routine(每日 01:30 UTC)已在跑。其余三项逐条核查:`src/quant/scout/`
  下只有 `insights.py`/`models.py`/`sources.py` 三个文件,grep 全仓库 `semantic_scholar`/
  `openalex`/`OpenAlex`/`SemanticScholar` 只命中 BACKLOG 自身和一条 curated 洞见文本(对标调研,非
  实现)——**新侦察源 fetcher 未做,保留**。未发现任何 LLM 自动蒸馏 auto→curated 的调度代码——
  **LLM 蒸馏环未做,保留**。`quant.scout.insights` 的 schema 里没有「下一步」字段联动 BACKLOG 的
  代码路径——**洞见→行动闭环未做,保留**。三项均仍是真正的待办,不是过期条目。
  **对标调研(2026-07-09,curated 洞见已归档)**:开源最近对标 = **微软 RD-Agent(Q)**(MIT,
  LLM 多 agent 闭环坐在 qlib 上挖因子)——我们已有 qlib_lab 隔离环境=接入座位现成;其 Validation
  无 DSR/PBO 记账,定位=**提案引擎,我们的闸门当处决法庭**。次级可借:AlphaAgent 的 AST 原创性
  正则(加强 factory 去重/n_trials 记账)、OpenBB MCP(50+ 数据源发现面,隔离接入)。
  [ ] **RD-Agent(Q) 接入评估票(2026-07-09 用户裁定路线)**:**优先结构借用零 key**——Claude Code
  (订阅驱动)扮演 Synthesis/Implementation 环(LLM 出假设+写因子代码+按判决迭代),提案进
  vault→gate_vault_factor 与 factory 同 n_trials 纪律;RD-Agent 原生引擎(LiteLLM 后端,需 API
  key,DeepSeek 最廉 <\$10/轮)仅在要对照「其提案质量 vs Claude 轮」时配一次性 key 跑 qlib_lab
  隔离评估。定位铁律:任何挖矿 agent = 提案源,判决权在我们闸门。验收 = 一轮完整
  「agent 提案 → 闸门判决」进 ledger。
  > 核查(2026-07-08):仓库内 grep `RD-Agent`/`RDAgent` 只命中 `research/insights/2026-07-09.json`
  的对标调研记录本身,`quant.scout`/`qlib_lab/` 下没有任何 RD-Agent 接入代码或 vault→
  `gate_vault_factor` 的 Synthesis/Implementation 环实现。**验收标准(一轮「agent 提案 → 闸门判决」
  进 ledger)未达成,仍完全开放,保留**。
  **数据/论文侦察接入原则(用户裁定)**:OpenBB 走**纯 MCP 连接**(独立进程+协议边界,零 pip
  耦合;平台 MIT 免费,商业 provider 每源单独 key 按需付,免费源 FRED/SEC/yfinance 零配置);
  论文工具(URSA/PaperScout 系)是论文原型**不接**,adapter 直接打底层免费 API
  (Semantic Scholar/OpenAlex)——比 adapter 打项目还薄一层。
