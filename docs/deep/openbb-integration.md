# OpenBB 接入本仓数据仓库

> 一句话:**OpenBB 是采集 facade + 发现面,不是第二套 warehouse。**  
> 生产 SoT 仍是 fornax `raw/<vendor>/` + 我们的 `bars/panel` 与分模式 typed 家族;  
> OpenBB 负责「一次接口探 50+ provider」,晋升后的轴才物化进 `raw/openbb/<provider>/`。

设计 SoT(仓库内路径,mkdocs 不编入站):
`docs/superpowers/specs/2026-07-18-openbb-warehouse-integration-design.md`。  
先验裁定:2026-07-09「新 vendor 默认 `OpenBBSource` 薄 adapter」+「侦察走纯 MCP」。

---

## 1. 为什么要接 / 为什么不能全接

| 要 | 不要 |
|---|---|
| 长尾模态发现(固收、多国宏观、ETF、新闻…)边际成本低 | 替换 EODHD/jqdata/ccxt/EDGAR 生产路径 |
| 第二源对账(FRED vs 自有 macro、Yahoo vs EODHD 探针) | 把 OBBject 直接喂 `run_experiment` 当 panel |
| 新 vendor 薄 adapter 模板化 | 主依赖树强制安装整包 OpenBB |
| Agent 经 MCP 侦察 | 信任 FMP/Yahoo「最新财报」为 PIT |

教训对齐:MO spinoff、CN row-pick、Polymarket 无 OpenBB provider——**大一统采集 ≠ 大一统正确性**。

---

## 2. 架构(Hybrid C)

```mermaid
flowchart TB
  subgraph discover [发现轨]
    MCP[openbb-mcp]
    PROBE[quant openbb probe]
  end
  subgraph fetch [采集 facade]
    OBB[OpenBB providers]
    SRC[OpenBBSource / typed bridges]
  end
  subgraph warehouse [本仓 warehouse]
    RAW["raw/openbb/provider/..."]
    BARS[bars / MACRO_COLS / RECORD_COLS]
    PANEL[ohlcv_panels / pit panels]
    GATE[audit + reconcile]
  end
  MCP --> OBB
  PROBE --> OBB
  OBB --> SRC
  SRC -->|晋升后物化| RAW
  RAW --> BARS
  BARS --> GATE
  GATE --> PANEL
  PANEL --> EXP[run_experiment / jungle]
```

- **默认 bars 源不变**:`config/markets/*.yaml` 的 `data.source: raw` 仍只读 fornax。  
- OpenBB 仅 **opt-in**(`register(..., "openbb", ...)` 或显式构造 `OpenBBSource`)。  
- OpenBB SDK **隔离安装**(勿并入主 `[scheduler]` env——与 prefect/websockets 冲突):
  `uv venv .venv-openbb && uv pip install --python .venv-openbb openbb`。
  主树只含 `quant.data.openbb` facade(懒导入)。

---

## 3. 能拿到什么:模态 × 市场

### 3.1 量价

| 轴 | OpenBB 入口(示例) | 市场 | 对本仓价值 |
|---|---|---|---|
| 股票/ETF/指数日线 | `obb.equity.price.historical` / `obb.index.price.historical` | US 强;全球视 provider;CN 弱 | 探针/对账;SoT 仍 EODHD |
| FX | `obb.currency` / equity 路由视版本 | G10/EM 视 provider | 对账;SoT 仍 EODHD FX |
| Crypto | `obb.crypto` | 主流 CEX 符号 | 对账;perp/funding 仍直连 |
| 商品 | `obb.commodity` | 弱–中 | 探索 |
| 日内 | interval 参数 + Polygon/FMP 等 | US 中 | 易腐,要自建归档 |

### 3.2 非量价

| 轴 | OpenBB 入口 | PIT? | 对本仓价值 |
|---|---|---|---|
| 宏观 | `obb.economy` + FRED/OECD/IMF/BLS | 发布日需自证;ALFRED vintage 我们已有直连更硬 | **高** — catalog 扩展 + 对账 |
| 固收 | `obb.fixedincome` | 序列级 | regime / overlay |
| 基本面报表 | `obb.equity.fundamental.*` | **默认否**(重述/最新值常见) | 探索;生产 PIT=EDGAR |
| 分析师一致预期 | estimates/targets 类 | 差–中(付费更深) | 默认不买 |
| 期权 | `obb.derivatives` | 链快照无历史则差 | 探索;生产=自建归档 |
| 新闻 | `obb.news` | 时间戳可读但历史浅 | 归档优先于回测 |
| 监管 | `obb.regulators` / SEC / Congress / CFTC | SEC 好;COT 视表 | SEC 已直连;COT 可探 |
| Fama-French | `obb.famafrench` | 静态表 | 与 Ken French 源重叠 |

详细矩阵与「已有轴 vs 增值」见设计 SoT §3
(`docs/superpowers/specs/2026-07-18-openbb-warehouse-integration-design.md`)。

---

## 4. 数据契约(data contract)

声明文件:

| 契约 id | 作用 |
|---|---|
| `openbb.facade` | 元契约:facade 纪律、路径前缀、禁止默认 SoT |
| `openbb.equity_hist` | 股权史探针轴(schema 由 probe 填实) |
| `openbb.equity_5m` | yfinance 5m 日内轴(零 key;深度 ~60d,需前向归档) |
| `openbb.macro_fred` | FRED 经 OpenBB 的第二源宏序列 |

查看:

```bash
uv run quant data-contracts --id openbb.facade
uv run quant data-contracts | rg openbb
```

晋升新轴 = 复制 `_TEMPLATE.yaml` → 填真实 schema → 归档进 `raw/openbb/<provider>/` →
`scripts/data_contract_scan.py` 可扫。

---

## 5. 接口要点

Epic `qs-p45` **已关**(PR #330 子票齐):下列组件在 `src/quant/data/openbb/` 已落地。
**仍成立的硬边界:**OpenBB **永不**成为 us/fx/crypto/cn 默认 `data.source`;密钥只在
`~/.openbb_platform/`;CI 零网络(probe 可吃 snapshot)。

```python
# opt-in:需隔离 OpenBB venv / extra,形状已钉死
from quant.data.openbb import OpenBBSource
from quant.data.openbb.source import OPENBB_YF_5M_DATASET, YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS

src = OpenBBSource(provider="yfinance")
df = src.fetch_bars(Symbol.parse("us.stock.AAPL"), start, end)  # → [ts,ohlcv] UTC

# 5m 日内(零 key):timeframe="5m"; Yahoo 仅保留 ~60d(YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS)
bars_5m = src.fetch_bars(Symbol.parse("us.etf.SPY"), start, end, timeframe="5m")
# 物化: archive_frame(..., provider="yfinance", dataset=OPENBB_YF_5M_DATASET, key="SPY")
# → raw/openbb/yfinance/equity_5m/SPY.parquet
```

| 组件 | ABC / 契约 | 源码 |
|---|---|---|
| `OpenBBSource` | `DataSource.fetch_bars` (含 `1d`/`5m`/`1h`…) | [`openbb/source.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/openbb/source.py) |
| `OpenBBMacroSource` | `MacroSource.fetch` → `MACRO_COLS` | [`openbb/macro_src.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/openbb/macro_src.py) |
| `reconcile_catalog_openbb` | catalog `fred=` 宇宙 × OpenBB FRED 水平对账(`pit:false`) | [`openbb/macro_recon.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/openbb/macro_recon.py);驱动 `research/xsource_openbb_macro_reconcile.py` |
| `OpenBBFundamentalSource` | `FundamentalSource.fetch` → `RECORD_COLS`; live 默认 `obb.equity.fundamental.ratios/metrics`(provider=fmp);无 filed_date 不得 `pit:true`(探索轴;生产 PIT=EDGAR) | [`openbb/fundamental_src.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/openbb/fundamental_src.py) |
| `archive_frame(...)` | 只写 `raw/openbb/<provider>/…` | [`openbb/archive.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/openbb/archive.py) |

未安装 OpenBB → `OpenBBUnavailableError`(响亮失败,对标 `RawUnavailableError`)。

### 5.1 yfinance 5m 日内深度(qs-oie)

| | |
|---|---|
| 路由 | `obb.equity.price.historical(..., interval="5m", provider="yfinance")` |
| 凭证 | 零 key |
| 实测 | 2026-07-18 SPY → 3042 行 5m bars |
| **深度上限** | **~60 日历日**(Yahoo 保留窗);常量 `YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS` |
| 归档路径 | `raw/openbb/yfinance/equity_5m/{symbol}.parquet` |
| 契约 | `openbb.equity_5m` |
| SLA | 无法回填 60d 以前 → **前向归档**才谈多年深度(同日内易腐纪律) |
| 非目标 | 不替换 fornax EODHD 5m;不改 `markets/*.yaml` 默认 `data.source` |

---

## 6. 管线五段

1. **发现** — MCP 或 `quant openbb probe`(可 `--snapshot` 离线)产出覆盖矩阵  
2. **采集** — 指定 provider + 限速  
3. **Raw** — `archive_frame` 物化 `raw/openbb/<provider>/…` + manifest  
4. **适配 + 闸** — 映射到 bars/typed + audit/对账  
5. **消费** — 仅经 panel/bundle 进研究闸  

存量归档器(`eodhd_archive.py`)不混写 OpenBB。

---

## 7. CLI / MCP

```bash
# 离线发现(CI 安全,吃 snapshot):
uv run quant openbb probe --snapshot path/to/providers.json

# 在线(需隔离 OpenBB venv 上 PYTHONPATH + ~/.openbb_platform/user_settings.json):
#   uv venv .venv-openbb && uv pip install --python .venv-openbb openbb
PYTHONPATH=.venv-openbb/lib/python3.11/site-packages uv run quant openbb probe
```

**MCP 侦察(进程外):**不把 `openbb-mcp` 写进主依赖。本机/fornax 另开进程:

```bash
# 先: uv tool install openbb-mcp(或当前 ODP MCP 包名)
# 凭证仍在 ~/.openbb_platform/user_settings.json
openbb-mcp   # 再把 Cursor/Claude MCP 配置指到该 server
```

Scout / agent 只经 MCP 协议发现长尾轴;生产物化仍走 `quant.data.openbb.archive` → `raw/openbb/`。

## 8. 安装与 API Key

### 8.1 OpenBB

| | |
|---|---|
| GitHub | https://github.com/OpenBB-finance/OpenBB |
| Docs | https://docs.openbb.co/platform |
| Credentials 说明 | https://docs.openbb.co/odp/python/settings/user_settings/api_keys |
| 本地凭证路径 | `~/.openbb_platform/user_settings.json` |

最小 JSON 模板:

```json
{
  "credentials": {
    "fred_api_key": "REPLACE",
    "fmp_api_key": "REPLACE",
    "polygon_api_key": "REPLACE",
    "tiingo_token": "REPLACE"
  }
}
```

### 8.2 建议申请顺序

| 优先级 | Provider | 费用 | 申请 |
|---|---|---|---|
| P0 | **FRED** | 免费 | https://fred.stlouisfed.org/docs/api/api_key.html |
| P1 | **FMP** | 免费档有日配额 | https://site.financialmodelingprep.com/developer/docs |
| P1 | **Polygon** | 免费档有限 | https://polygon.io/dashboard/signup |
| P2 | Tiingo | 免费档 | https://www.tiingo.com/account/api/token |
| P2 | Alpha Vantage | 免费但严限速 | https://www.alphavantage.co/support/#api-key |
| 按需 | Intrinio / Benzinga / Tradier / TradingEconomics | 付费 | 见设计文档 §7.2 |
| 零配置 | Yahoo / SEC(需 UA) | 免费 | — |

配完 FRED(+可选 FMP)后告诉实现 agent,即可开「Macro 桥」与「equity probe」子票。  
**密钥不要进仓库。**

---

## 9. 与正确性层的边界

| 层 | 谁负责 |
|---|---|
| HTTP/SDK 调用、字段标准化 | OpenBB |
| Symbol 映射、UTC bars、raw 物化 | 我们的 thin adapter |
| PIT 成分、filed_date、spinoff 事件、跨源对账、audit | **永远我们** |
| 默认研究入口 `ohlcv_panels` | **永远 fornax raw 路径** |

---

## 10. 票据状态(历史)

Epic **`qs-p45`** OpenBB × data warehouse — **CLOSED**(子票 1–7 随 PR #330 齐;勿再当开放 backlog)。

| 子票 | 内容 | 状态 |
|---|---|---|
| `qs-p45.1` | `[openbb]` extra + `OpenBBUnavailableError` + client 边界 | 已合 |
| `qs-p45.2` | `OpenBBSource.fetch_bars` + Symbol 映射 + fixture | 已合 |
| `qs-p45.4` | Macro 桥(FRED) + catalog 对账 | 已合 |
| `qs-p45.3` | `archive_frame` + `raw/openbb` + manifest | 已合 |
| `qs-p45.5` | Fundamental 桥(显式 non-PIT) | 已合 |
| `qs-p45.6` | CLI `quant openbb probe` | 已合 |
| `qs-p45.7` | MCP 侦察接线文档 | 已合 |

开放工程债另走 beads(跨源对账 epic `qs-m74` 亦已关);**禁止**把 OpenBB 改成默认 `data.source: raw` 的替代。

后续:`qs-oie` 已把 yfinance **5m** 接进 `OpenBBSource` + `openbb.equity_5m` 契约(深度 ~60d
文档化);研究票(如 expiry-day)可显式构造 `OpenBBSource(provider="yfinance")` 取 5m,无需
EODHD 5m 订阅——样本仍受 60d/前向归档约束。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [数据管线](data-pipeline.md) · [数据治理](data-governance.md) |
| 下游 | [仓库状态(自动生成)](data-warehouse.md) · [数据层与自动化](data-layer-and-automation.md) |
| 同域 | [3 · 扩展缝](../architecture/seams.md) · [2 · 数据面](../architecture/data-flow.md) |
| ADR / concepts | [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · [架构与数据流](../concepts/architecture-and-data-flow.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [入职](../engineer/index.md)
- **源码:** [`src/quant/data/openbb/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data/openbb) · 契约 `config/data_contracts/openbb_*.yaml` · CLI `quant openbb probe`
- **设计 SoT(站外路径):** `docs/superpowers/specs/2026-07-18-openbb-warehouse-integration-design.md`
- **外部:** [OpenBB Platform docs](https://docs.openbb.co/platform) · survey:[`research/data_sources_survey.md`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/research/data_sources_survey.md)
