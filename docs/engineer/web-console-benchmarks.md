# 13 · Web 研究台选型标杆

子项目 A(React 外壳 + FastAPI + 因子实验室页,见 [设计哲学与 seam 地图](../architecture/index.md)
与 spec `docs/superpowers/specs/2026-07-07-quant-web-frontend-A-foundation-design.md`)已合 main。
本页归档 B/C 的**外部标杆调研**——哪些开源件可以**直接拿来用**,哪些闭源产品值得**抄思想**。
结论先行(落地状态以「落点」为准):

- **B 已落地**(一句):Perspective client-mode 数据工作台 + K 线页(`/data`),经 `/api/data/*`
  拉 Arrow 切片;服务端 virtual/WS 与 R2 下推仍属后续。
- **C 已落地**:Scalar(`/api/docs`)+ mkdocstrings API ref + 架构页外链(文档站 /
  `module-graph` / DeepWiki)已有;**构建时从 import 图自动重生 mermaid** 也已落地
  (#408 / `qs-80r`,父 epic `qs-9i7`;import-linter 契约闸亦已落地 → `qs-gkh`,`.importlinter`)。

## B · 数据探索工作台

需求回顾(spec §1):跨市场/跨币种、raw/bars/panel 数据分层切片、活数据在 fornax(`~/dataset`
jqdata、`~/workspace/zc/data_lake` EODHD raw 归档),浏览器经 SSH 隧道访问。

### 直接拿来用(开源)

| 部件 | 许可 | 为什么是它 · 和本仓库的对接点 |
|---|---|---|
| **FINOS Perspective** | Apache 2.0 | **核心候选**。J.P. Morgan 交易台出身、捐给 FINOS 的流式数据切片组件:C++ 查询引擎编译成 WASM(浏览器内 pivot/filter/聚合)+ datagrid/D3FC 图表插件,React 自定义元素直接嵌 A 外壳。关键是它的 **Python 服务端 virtual 模式**:数据留在服务端,浏览器经 WebSocket 拉 Apache Arrow 视图——正好匹配"大面板留 fornax、浏览器只看切片"的约束,FastAPI 加一个 WS 端点即可 |
| **DuckDB(+httpfs)** | MIT | 已在栈内(`DuckDBStore` 是 canonical 本地存储)。httpfs 谓词下推/分区裁剪远程查 parquet,是 beads「intraday → R2」类票的同款思路;fornax 上直接对 data_lake 分区 parquet 建只读视图,B 的后端就是"DuckDB SQL → Arrow → Perspective" |
| **klinecharts** | Apache 2.0 | 金融 K 线/时序渲染(轻量、canvas 性能好)。B 的行情切片页选用它(替代原评估的 lightweight-charts);A 的组件套件加一个 `CandleChart` 即可 |
| **marimo** | Apache 2.0 | git 友好的纯 `.py` 反应式 notebook,内建 SQL/DuckDB cell,可一键部署成 web app。研究员侧 ad-hoc 探索(现在散落在 `research/*.py` 冒烟脚本)的体面替代;与 B 的固定报表页互补,不冲突 |
| **PyGWalker / Graphic Walker**(Kanaries) | Apache 2.0 | Tableau 式拖拽探索,React 组件可嵌 A 外壳、pandas DataFrame 直接喂。定位比 Perspective 轻(无流式),适合 panel 级研究面板的一次性探索 |
| **D-Tale**(Man Group) | MIT | 给 DataFrame 一键起 web 探索界面,零集成成本——B 动工前的临时过渡工具(fornax 上 `dtale.show(df)` + 隧道即用) |
| **ArcticDB**(Man Group) | BSL 1.1 | 带版本的时序面板存储标杆。暂不引入(CsvBarStore/DuckDB/parquet 够用),但它的 versioned time-series + 去重追加设计是 bars/panel 存储将来扩容时的参照;BSL 对内部使用无碍 |

### 学习对象(闭源)

- **kdb+/q Insights dashboards**:tick 级切片的金标准。核心思想=**查询下推到数据端,浏览器永远只拿视图**——我们的对应实现就是 DuckDB 下推 + Perspective virtual 模式,不需要买 kdb。
- **Bloomberg Terminal / BQuant**:统一 symbology 让"任何标的任何切片三键可达"。仓库的 `Symbol(market.kind.code)` 体系已对齐这个思想;B 的 UI 应该继承它(一个全局 symbol 搜索框,而不是每页各自选标的)。
- **Hex / Deepnote**:notebook 与参数化 app 的混合 UX。A 的 params→query→refetch 已是这个模式的雏形;B 值得抄的是"探索结果一键固化成可分享的参数化页面"。
- **Goldman Marquee / GS Quant**:卖方把内部风险/定价平台开 API 的组织学标杆;配套的 [GS Quant](https://github.com/goldmansachs/gs-quant) 是开源 Python 库,其 risk/backtest API 形状可读可参考。

### 数据访问方式(B 的先决决策,spec §1 已标注)

三选一,决定 B 的后端形态:① **SSH 隧道直连 fornax uvicorn**(A 的现状延伸,零新件,单用户);
② fornax 起只读数据 API(FastAPI 加 `/api/data/*`,Perspective WS 也挂这),本地/云端前端远程调
——**推荐**,与 A 同栈;③ 数据同步出来(R2 parquet + DuckDB httpfs,开放工作见 beads)——规模最大,
留给 intraday 上 R2 之后。现行落地走 ② 的 client-mode 切片(非 Perspective server virtual)。

## C · 架构/API 文档浏览器

需求回顾(spec §1):模块 drill-down、反解 repo 文档、**尽量靠外部工具**(明确不自研)。

### 直接拿来用(开源)

| 部件 | 许可 | 为什么是它 · 和本仓库的对接点 |
|---|---|---|
| **Scalar** | MIT | FastAPI 的 OpenAPI 挂上去一行出现代三栏 API 文档 + 内建 try-it 客户端(2026 年新项目的默认选择:OpenAPI 3.1 全支持,比 Swagger UI 现代、比 Redoc 多交互)。A 的后端已有 OpenAPI(类型契约就是从它生成的),`scalar-fastapi` 挂 `/api/docs` 即可 |
| **mkdocstrings[python]** | ISC | 文档站已是 mkdocs-material——加此插件即可从 docstring 自动生成 API reference(四大 ABC、`run_experiment`、`quant.reports` 等),零新栈;`uv run --extra docs mkdocs build --strict` 关卡照旧 |
| **GitDiagram / DeepWiki-Open / RepoWiki** | MIT 等 | LLM 生成 codebase wiki + Mermaid 架构图的开源实现。GitDiagram(~15k★)的管线值得直接借:文件树+README → 三步 LLM → 可点击(链到源码)的 Mermaid 图。闭源 **DeepWiki**(Cognition)对公开 repo 免费——零成本先挂个链接,不满意再自托管 DeepWiki-Open |
| **Mermaid / D2 / Kroki** | MIT 等 | 图即代码。mkdocs-material 原生渲染 mermaid,与已有 mkdocs-drawio 并存;架构图优先 **AST 生成 mermaid**(见下),drawio 留给手绘大图。LLM mermaid **不是契约** |
| **import-linter + pydeps** | MIT | 包级 tier CI 已接 **import-linter**(`.importlinter`,`uv run lint-imports`,qs-gkh)——**勿双装 tach**。**模块图 SoT** 已由 `quant.docsgov.module_graph` AST→mermaid 在 mkdocs build 注入 [`module-graph.md`](../architecture/module-graph.md)(`qs-80r`);pydeps SVG 可选增强,不另起第二套边 |

### 学习对象(闭源/重型)

- **Spotify Backstage(TechDocs + software catalog)**:"docs-like-code + 组件目录"思想的标杆。对单 repo propshop 太重,**学概念不引入**——我们的等价物就是 mkdocs 站 + 本页这类 canonical 文档。
- **Sourcegraph / OpenGrok**:代码搜索;单 repo 用 GitHub 自带搜索 + 本地 grep 够用,不引入。

### C 的落地对照(原 MVP)

A 外壳「架构」页 + docs 站组装(无自研面)。对照原四项:

| 项 | 状态 |
|---|---|
| ① Scalar(`/api/docs`,复用 OpenAPI) | **已落地**(`ArchitecturePage` iframe + `scalar-fastapi`) |
| ② mkdocs + mkdocstrings API reference | **已落地**([API ref](../reference/api.md)) |
| ③ 模块图链到源码 | **已落地**:[module-graph](../architecture/module-graph.md)(构建时 AST 自动图)+ 外链 |
| ④ DeepWiki 外链兜底 | **已落地**(架构页外链) |
| 构建时从 import 图重生完整 mermaid | **已落地**(`quant.docsgov.module_graph`,#408 / `qs-80r`) |

LLM/DeepWiki 图仅补充叙事,**不是**架构契约;确定性边以构建时生成图为准(SoT)。

## 落点

开放工作以 **beads** 为准(`bd ready` / `bd show`;见 [issue tracker](../agents/issue-tracker.md))。
`research/BACKLOG.md` 已退役,勿再把实施票写回该文件。

| 子项目 | 状态 |
|---|---|
| **A** | 已合 main(外壳 + 因子实验室) |
| **B** | 已落地:Perspective client-mode + K 线页;`/api/data/*` Arrow 切片 |
| **C** | 已落地 — Scalar / mkdocstrings / 架构外链 + 构建时自动 mermaid(#408);import 契约闸已接 → `qs-gkh`(`uv run lint-imports`) |

本页只归档选型依据,不承载实施细节。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 入职](index.md) · [1 · 设计哲学](../architecture/index.md) |
| 下游 | Web 源码 `src/quant/web/` · `frontend/` |
| 同域 | [能力速查 · web](../reference/capabilities.md) |
| ADR / concepts / deep | [Cloud Review 闭环](../guides/cloud-review-loop.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [DecayMonitor / 研究台](../architecture/index.md)
- **源码:** [`src/quant/web/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/web) · `frontend/src/`
- **外部:** 选型标杆以页内表格为准(Perspective / klinecharts 等)—接库勿绕过本仓报告 API
