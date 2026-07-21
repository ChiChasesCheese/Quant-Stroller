# OpenBB × 本仓 data warehouse 集成设计

日期:2026-07-18  
状态:**设计已落文档 + beads epic 已建票**;实现按子票推进  
范围:把 [OpenBB ODP](https://github.com/OpenBB-finance/OpenBB) 接进现有
`raw → bars → panel` 契约与分模式 typed 家族,而不把它当成第二套 warehouse。

相关先验裁定(不重开辩论,本设计只收口落地):

| 日期 | 裁定 | 含义 |
|---|---|---|
| 2026-07-09 | 新 vendor 默认 `OpenBBSource(provider=...)` 薄 adapter | 重合只在**采集层**;PIT/对账/audit 正确性层仍是我们的 |
| 2026-07-09 | OpenBB 走**纯 MCP** 做侦察 | 独立进程 + 协议边界,零强制 pip 耦合主树 |
| 2026-07-09 | Polymarket 例外 | OpenBB 无该 provider → 直连薄 adapter |
| 既有 survey | Top 生产源直连优先 | EDGAR zips / FINRA / Binance Vision 等 OpenBB 做不深或不覆盖 |

Canonical 中文深度页:`docs/deep/openbb-integration.md`。

---

## 1. 问题与目标

### 1.1 OpenBB 是什么(对我们)

OpenBB **不是数据商**,是 **ODP(Open Data Platform)**:统一路由 + 标准化模型 + 多 provider 插件。
消费面同时有 Python SDK(`from openbb import obb`)、REST(`openbb-api`)、MCP(`openbb-mcp`)、
CLI、Workspace。数据质量与覆盖 = 你装了哪些 provider + 哪些 key。

### 1.2 本仓已有什么

- SoT = **fornax** raw archive(`QUANT_RAW_ROOT` / `data_lake/raw/<vendor>/…`)
- 三段契约:**raw → bars → panel**(ADR-0002)
- 分模式 typed 家族:`DataSource`(bars)、`FundamentalSource`、`MacroSource`、options /
  shortdata / funding / insider / sentiment / polymarket…
- 声明层:`config/data_contracts/*.yaml` + `quant data-contracts` + scan
- 正确性层:`audit_bars` / `health.cross_source_reconcile` / PIT 工具 / spinoff 教训

### 1.3 目标

1. **发现面**:用 OpenBB 路由器把「还没接的长尾模态」一次扫全(模态 × 市场 × provider)。
2. **采集缝**:新 vendor 第一选项 = 薄 facade → 我们的 bars/typed 契约(不平行造第二套 API)。
3. **物化纪律**:只有晋升为生产 feed 的轴才写入 `raw/openbb/<provider>/…`;默认不把 OpenBB
   当 SoT、不静默替换 EODHD/jqdata/ccxt。
4. **可操作 setup**:列清零 key / 免费 key / 付费 key 与申请 URL,用户配完即可开 Phase 1。

### 1.4 非目标

- 不把存量 EODHD / jqdata / ccxt / EDGAR 直连迁到 OpenBB(归档/credit/重述/PIT 特殊需求会丢)。
- 不把 OpenBB Workspace / Excel / 商业 UI 接进研究闸。
- 不把 OpenBB quantitative/technical/econometrics 分析路由当 alpha 引擎(我们有自己的因子与闸门)。
- 不为「每个 OpenBB endpoint」建契约——只给**我们决定物化的轴**建契约。

---

## 2. 方案对比(2–3 选 1)

| 方案 | 做法 | 优点 | 缺点 | 判决 |
|---|---|---|---|---|
| **A. 纯 MCP 侦察** | agent 只经 MCP 调 OpenBB;仓库零 `openbb` 依赖 | 与 07-09 裁定一致;主树干净 | 无法做可复现 archiver / CI fixture 物化 | 保留为 **侦察轨** |
| **B. 全量 Python SDK 进主树** | `openbb` 进默认依赖;一切经 `obb.*` | 调用面广 | 依赖树重、provider 漂移、易变成第二 warehouse | **否决** |
| **C. Hybrid facade(推荐)** | MCP=侦察;可选 `[openbb]` extra=归档/适配;物化进 `raw/openbb/<provider>/`;typed 家族吃我们的契约 | 兼顾发现速度与正确性层;存量源不动 | 多一条「晋升门」(discover→probe→archive→contract) | **采用** |

推荐 **C**:OpenBB = **采集 facade + 发现面**,fornax raw + 我们的 typed 家族 = **warehouse SoT**。

---

## 3. 模态 × 市场覆盖矩阵(discovery 摘要)

OpenBB 路由器(ODP Python)大致命名空间如下。单元格含义:
**强**=多 provider / 常用研究路径; **弱**=有路由但覆盖浅或依赖付费; **—**=不指望。

| 模态(我们仓库词) | OpenBB 路由族 | us.stock | cn.stock | fx | crypto | 期货/商品 | 固收 | 宏观 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| **量价 OHLCV 日线** | `equity.price` / `index.price` / `etf` / `currency` / `crypto` / `commodity` | 强 | 弱(符号/交易所后缀) | 强 | 强 | 弱–中 | — | 生产仍以 EODHD/jqdata/ccxt 为准 |
| **量价 日内** | 同上 + interval/interval | 中(Polygon/FMP/Intrinio) | — | 弱 | 中 | 弱 | — | 易腐;需自建归档 SLA |
| **公司行动** | equity 附带 dividends/splits | 中 | 弱 | — | — | — | — | spinoff 仍要独立事件表 |
| **基本面报表** | `equity.fundamental.*` | 强(FMP/Intrinio/Polygon) | 弱 | — | — | — | — | **PIT 默认不可信**;生产 PIT 仍 EDGAR |
| **估值/比率/分析师** | fundamental + estimates/targets | 中–强(多付费) | 弱 | — | — | — | — | 一致预期 = 付费轴 |
| **期权链/派生** | `derivatives.options` | 中 | — | — | 弱(Deribit 多半直连) | — | — | 历史深度常缺 → 前向归档 |
| **宏观序列** | `economy` / FRED / OECD / IMF / BLS | n/a(宏观) | n/a | n/a | n/a | n/a | n/a | **强**;与我们 macro catalog 重叠,可做第二源对账 |
| **固收曲线/信用** | `fixedincome` | n/a | n/a | n/a | n/a | n/a | 中–强(FRED 等) | 适合 regime / overlay |
| **新闻/情绪** | `news` / Benzinga 等 | 中(付费更深) | 弱 | 弱 | 弱 | — | — | 历史常浅;归档优先 |
| **监管披露** | `regulators` / `sec` / congress / CFTC | 强(SEC 免费) | — | — | — | COT 弱–中 | — | SEC 我们已有 edgartools 直连 |
| **ETF 持仓/流** | `etf` | 中 | 弱 | — | — | — | — | 可作长尾探索 |
| **Fama-French** | `famafrench` | n/a | n/a | n/a | n/a | n/a | n/a | 与我们 Ken French 源重叠 |
| **另类(预测市场等)** | — | — | — | — | — | — | — | Polymarket **无** → 已直连 |

### 3.1 对我们仓库「已有 vs OpenBB 增值」

| 我们已有生产轴 | OpenBB 角色 |
|---|---|
| US/FX/crypto EODHD raw | **对账第二源 / 长尾交易所**,不替换 SoT |
| CN jqdata (+ AkShare splice) | 一般**不经 OpenBB**(覆盖弱) |
| EDGAR fundamentals PIT | OpenBB SEC/FMP = 探索或交叉核对;**不替代 filed_date PIT** |
| macro (FRED/ALFRED/EODHD/CBOE…) | OpenBB FRED/OECD/IMF = **catalog 扩展 + 对账** |
| FINRA short / Form4 / funding / polymarket | **直连优先**(OpenBB 无或不深) |
| CBOE/Deribit 期权快照归档 | OpenBB 可探;生产归档仍自建 daemon |

### 3.2 维度清单(每个物化轴契约必须写清)

1. **identity**:`Symbol` / vendor symbol / CIK / series_id 映射  
2. **time**:日历、时区、bar 时间戳约定(UTC midnight vs session)  
3. **adjustment**:未复权 / split-only / split+div / total-return  
4. **PIT**:可见时刻列(filed_date / release_date / asof);默认 `pit: false` 直到证明  
5. **universe**:成分掩码是否存在;禁止「今日名单回填历史」  
6. **cadence / freshness_sla**  
7. **legality / license**:再分发限制、非商业条款  
8. **cost**:credits / rate limit / 付费档  

---

## 4. Data contract 设计

### 4.1 契约分层

```
config/data_contracts/
  openbb_facade.yaml          # 元契约:OpenBB 是 facade,不是 SoT
  openbb_equity_hist.yaml     # 示例物化轴(探针后填真实 schema)
  openbb_equity_5m.yaml       # yfinance 5m 日内(深度~60d;前向归档)
  openbb_macro_fred.yaml      # 与 macro catalog 对齐的第二源
  openbb_<axis>.yaml          # 仅「晋升」后的轴才新增
```

规则:

- **元契约**声明:任何 `source: openbb` 的数据集,物理路径必须是
  `raw/openbb/<provider>/…`,且 `notes` 写清「不得作为 us.stock 默认 bars」。
- **子契约**按**模态轴**建,不按 OpenBB 路由函数名堆文件。
- 晋升门(见 §6):`probe` 通过 → 填真实 `schema/coverage` → `data_contract_scan` 可检 →
  才允许 research 脚本依赖该轴。

### 4.2 元契约字段约定(相对 `_TEMPLATE.yaml` 增量)

| 字段 | OpenBB 特有含义 |
|---|---|
| `source` | 固定 `openbb` |
| `provider` | 底层商(`yfinance`/`fmp`/`fred`/…) |
| `obb_route` | 如 `equity.price.historical` |
| `stage` | 物化后为 `raw`;读出适配后进 bars/typed |
| `pit` | 默认 `false`;仅当可见时刻列被证明后改 `true` |
| `facade` | `true` |

---

## 5. 接口 / API 设计

### 5.1 包边界

```
src/quant/data/openbb/
  __init__.py
  client.py       # 可选:包装 obb / 或 MCP 客户端;隔离 extra
  map_symbol.py   # Symbol ↔ provider ticker
  to_bars.py      # OBBject/DataFrame → [ts,ohlcv] UTC
  to_macro.py     # → MACRO_COLS
  to_fundamentals.py  # → RECORD_COLS(+ filed_date 缺失则拒 PIT)
  source.py       # OpenBBSource(DataSource) 薄 adapter
  archive.py      # 写入 raw/openbb/<provider>/… 幂等
```

依赖:主树**不**安装 `openbb` 元包(`pyproject` 的 `[openbb]` extra 为空声明——与
`[app]`/prefect 的 websockets 钉冲突)。SDK 装隔离 venv;facade 懒导入。  
MCP 侦察轨同样零主树耦合。

### 5.2 公共 API(库内)

```python
# 1) bars 缝 — 实现 DataSource ABC,不新造平行 API
class OpenBBSource(DataSource):
    name = "openbb"
    def __init__(self, provider: str, *, route: str = "equity.price.historical"): ...
    def fetch_bars(self, symbol, start, end, timeframe="1d") -> pd.DataFrame: ...

# 2) 注册(声明式,不改死 if/else)
register("us.stock", "openbb", lambda: OpenBBSource(provider="yfinance"))
# yaml: data.source 仅 opt-in;默认仍 raw

# 3) typed 家族桥 — 只在字段能映射时启用
class OpenBBMacroSource(MacroSource): ...
class OpenBBFundamentalSource(FundamentalSource):
    # 若无可靠 filed_date → fetch 可跑,但 audit 标 pit:false;禁止进 as_of_panel 生产路径
```

### 5.3 对外表面

| 表面 | 用途 | 约束 |
|---|---|---|
| Python `OpenBBSource` | 研究探针 / 对账 | `[openbb]` extra;测试 mock 网络 |
| CLI `quant openbb probe …`(子票) | 人手/agent 扫 coverage | 只读、打 JSON 报告 |
| MCP `openbb-mcp` | scout / 想法发现 | 进程外;密钥在 `~/.openbb_platform/` |
| REST `openbb-api` | 可选本地 dashboard | **不**替代 fornax SoT |

### 5.4 错误语义

- 未装 extra → `OpenBBUnavailableError`(fail loud,对照 `RawUnavailableError`)
- provider 无 key → 明确 `ProviderCredentialError`,列出申请 URL(见深度页)
- 符号映射失败 → 该票进 `missing`,不静默改 ticker
- 基本面无 `filed_date` → 允许存 raw 探索库,**禁止**标记 `pit: true`

---

## 6. Data pipeline 设计

```
[Discover]  MCP / obb.coverage / probe CLI
    → 模态×provider 矩阵 + 缺口报告(进 research/ 或 data_status)
        ↓ 晋升门:有研究假设 + 覆盖/成本可接受 + 不与 SoT 重复无增值
[Fetch]     OpenBB provider call (限速/重试)
        ↓
[Raw]       raw/openbb/<provider>/<dataset>/<symbol>.parquet  (只追加)
            + _state/manifest.jsonl
        ↓
[Adapt]     to_bars / to_macro / to_fundamentals
            → 现有 DataSource / MacroSource / FundamentalSource 契约
        ↓
[Gate]      audit_* + (可选) cross_source_reconcile vs EODHD/EDGAR/FRED
        ↓
[Panel]     仅当轴需要横截面:复用 ohlcv_panels / pit.as_of_panel / macro panels
        ↓
[Consume]   run_experiment bundle / jungle providers / overlays
```

编排建议(子票落地):

1. **不**把 OpenBB 塞进 `eodhd_archive` 主循环。  
2. 新脚本 `scripts/openbb_archive.py`(镜像 eodhd_archive 的断点/manifest 纪律)。  
3. Prefect/routine:仅对**已晋升契约**做日更;发现探针可周更。

---

## 7. Setup / API keys(用户配置清单)

### 7.1 OpenBB 本体

| 项 | 链接 / 命令 |
|---|---|
| 仓库 | https://github.com/OpenBB-finance/OpenBB |
| 文档 | https://docs.openbb.co/platform |
| Python 包 | 隔离 venv:`uv venv .venv-openbb && uv pip install --python .venv-openbb openbb` |
| 凭证文件 | `~/.openbb_platform/user_settings.json` |
| 凭证文档 | https://docs.openbb.co/odp/python/settings/user_settings/api_keys |
| MCP | `pip install openbb-mcp`(或文档当前包名);独立进程 |

### 7.2 Provider keys(按优先级)

| Provider | OpenBB credential 字段 | 费用档(典型) | 申请 URL | 本仓建议 |
|---|---|---|---|---|
| Yahoo Finance | 无 | 免费 | — | 探针默认;不可作 US SoT |
| SEC | 无(需 UA) | 免费 | https://www.sec.gov/os/accessing-edgar-data | 生产仍 edgartools 直连 |
| FRED | `fred_api_key` | 免费 | https://fred.stlouisfed.org/docs/api/api_key.html | **建议先配**;macro 对账 |
| OECD / IMF / BLS / CFTC | 多无或免费注册 | 免费 | 各机构站点 / OpenBB 扩展页 | macro / COT 探索 |
| FMP | `fmp_api_key` | 免费档有配额 | https://site.financialmodelingprep.com/developer/docs | 长尾 equity/fundamental 探针 |
| Polygon | `polygon_api_key` | 免费档有限 | https://polygon.io/dashboard/signup | 日内/美股第二源探针 |
| Tiingo | `tiingo_token` | 免费档 | https://www.tiingo.com/account/api/token | 可选 EOD 对账 |
| Nasdaq Data Link | `nasdaq_api_key` | 混合 | https://data.nasdaq.com/account/profile | 按需;经典表多已停 |
| Intrinio | `intrinio_api_key` | 付费 | https://intrinio.com/ | 默认不买 |
| Benzinga | `benzinga_api_key` | 付费 | https://www.benzinga.com/apis | 默认不买 |
| Tradier | `tradier_api_key` + account_type | 混合 | https://developer.tradier.com/ | 期权探索可选 |
| Trading Economics | `tradingeconomics_api_key` | 付费 | https://tradingeconomics.com/api/ | 默认不买 |
| Alpha Vantage | `alpha_vantage_api_key` | 免费严格限速 | https://www.alphavantage.co/support/#api-key | 仅玩具级 |

**Phase 0 用户最小 setup(建议你先做这 3 个):**

1. 装 OpenBB 隔离 env:`uv venv .venv-openbb && uv pip install --python .venv-openbb openbb`  
2. 申请并写入 **FRED** key(免费、高价值)  
3. (可选)申请 **FMP** 免费档做 equity/fundamental 探针  

把 key 放进 `~/.openbb_platform/user_settings.json` 的 `credentials` 块(模板见官方文档)。  
**不要**把 key 提交进 git / `.env` 共享给 CI(CI 继续 mock)。

---

## 8. 测试与验收

- 单元:fixture 录制的 OBBject/JSON → `to_bars` schema/UTC/排序;零网络  
- 契约:新 yaml 被 `quant data-contracts` 列出;`validate_contract` 在 fornax 有文件后可扫  
- 纪律:`test_layer_discipline` 允许 `raw/openbb` 仅出现在 `quant.data` / archive 脚本  
- 集成(手动/fornax):FRED 一条序列 vs 现有 macro store 相关/对账;Yahoo AAPL 一周 bars vs EODHD 收益相关  
- **禁止**:用 OpenBB 路径让默认 `data.source: raw` 静默降级  

---

## 9. 分期与 beads

Epic 下子票(实现顺序):

0. **Docs+契约骨架**(本 PR):设计 + 深度页 + 元契约 + changelog/nav  
1. **`[openbb]` extra + OpenBBUnavailableError + client 边界**  
2. **`OpenBBSource.fetch_bars` + Symbol 映射 + fixture 测试**  
3. **`scripts/openbb_archive.py` + raw/openbb 布局 + manifest**  
4. **Macro 桥(FRED) + 与 catalog 对账探针**  
5. **Fundamental 桥(显式 non-PIT) + 禁止误标 pit**  
6. **CLI `quant openbb probe` + coverage 报告**  
7. **MCP 侦察接线文档/可选 compose**(不强制进主依赖)  

Epic **`qs-p45`**;子票 `qs-p45.1`…`qs-p45.7`(见深度页 §9)。

---

## 10. Spec 自检

- [x] 无 TBD 占位(setup URL 已列;具体 schema 由 probe 子票填实)  
- [x] 与 ADR-0002 / 07-09 OpenBBSource 裁定一致  
- [x] 范围=集成设计+契约+票;不含把 OpenBB 变成默认 SoT  
- [x] 「OpenBB 基本面能否 PIT」歧义已钉死:默认否  

---

## 11. 用户审批后下一步

实现从子票 1 开始;本文件为 SoT 设计。若你要改「首个晋升轴」(例如先期权链而非 FRED),
在 epic 上改优先级即可,不必重写整份设计。
