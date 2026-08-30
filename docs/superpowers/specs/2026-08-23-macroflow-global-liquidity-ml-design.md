# macroflow — 全球流动性 / 资金流 ML 监测模块（设计）

日期 2026-08-23。路径：architectural。状态：v1 实现中（本 spec 与实现同 PR）。

## 0. 一句话

把「央行资产负债表 / 货币量 / 融资利率 / 跨市场波动与信用 / 链上稳定币 / 衍生品持仓 /
预测市场」这根仓内**完全缺失**的数据轴接进现有 `quant.data.macro` 契约，构造日频、PIT 正确的
全球流动性特征面板，用轻量 ML（ridge / LightGBM / 小 MLP，fornax 3090）做**滚动 OOS** 的
可预测性体检，过 `run_experiment` 闸出 ledger 判决，并给 web 控制台一个轮询刷新的
`/reports/macroflow` 页面。

**预设立场（来自既有裁决，不重跑）**：`project_macro_layer` 已证「宏观状态 = 跨市场*波动率*定律，
不是收益择时信号」。本模块的主假设是：**流动性存量/流量的变化率**（而非水平/状态）对
「风险资产 vs 避险资产」的*相对*流向有边际预测力；若 ML 只复现波动率定律而收益侧 OOS ≤ 0，
**REJECT 就是交付物**，模块仍作为监测仪表盘与数据资产保留。

## 1. 现状盘点（2026-08-23，五路只读盘点 + 本机探针）

### 1.1 仓内已有维度

| 轴 | 序列 | 源 / 入口 | 频率 | 起点 | PIT |
|---|---|---|---|---|---|
| 美债曲线 | UST3M/2Y/5Y/10Y/30Y | EODHD→Yahoo→ALFRED（`quant.data.macro`） | D | 2004 | ALFRED vintage 可选 |
| 股票波动 | VIX, VIX9D/3M/6M, VVIX | CBOE CDN | D | 2006–2011 | 不修订 |
| crypto 波动 | DVOL_BTC/ETH | Deribit | D | 2021-03 | 不修订 |
| 美元 / 信用 | DXY, HYG, LQD | EODHD/Yahoo | D | 2004/2007 | — |
| 跨市场参照 | SPX, EEM, EURUSD, BTC, ETH | EODHD/Yahoo | D | 2004 | — |
| 结构比 | PCR_TOTAL, CBOE_OPT_VOL, CME_ES_VOL, *_VOL_RATIO | CBOE/CME/OKX（CME 403 实质死） | D/M | — | 未 seed |
| 短端利率（资金费） | SR_* 各币种 | `market_data/macro/SR_*.csv` | D | — | — |
| 宏观聚合 | UNRATE（唯一） | ALFRED | M | 1948 | **真 PIT** |
| 持仓 | CFTC COT legacy/disagg/TFF | `quant.data.cot`（`published_at` 周五） | W | 1986 | 是 |
| crypto 资金费/OI | Binance Vision；Deribit | `quant.data.funding` | 8h | 2020 | 是 |
| 预测市场 | Polymarket Gamma/CLOB | `quant.data.polymarket`（Phase-0：taker 持有线 REJECT，数据层保留） | 12h | 2020+ | 是 |
| 情绪 / 搜索 / 空头 / 内部人 / 发行 | `quant.data.{sentiment,trends,shortdata,insider,issuance}` | 各 pipeline | 各异 | 各异 | 各异 |
| 跨资产面板（fornax 门控） | CN 期货/期权 IV、12 国股票、938 外汇对、商品 | `quant.data.crossasset` | D | 2000–2019 | 是 |

宏观指标（`quant.macro.indicators`）：term_spread / VRP / credit proxy / vol term structure /
`macro_risk_off_score` / `MacroVolTarget` overlay。既有判决：VRP>0 是唯一能用的降险信号；
risk-on/off 收益择时 REJECT；债券 carry ≈ 0；CN 融资流 / 龙虎榜流全 REJECT。

### 1.2 缺口（本模块要补的）

| 缺口 | v1 是否做 | 源（已探针可达） |
|---|---|---|
| Fed 资产负债表 WALCL、TGA(WTREGEN)、RRP(RRPONTSYD)、储备余额 WRESBAL、货币基础 | **做** | FRED `fredgraph.csv` 无 key |
| 美国 M1/M2、欧元区 M1/M2、中国 M0/M1/M2、日本 broad money | **做** | FRED；DBnomics→ECB BSI / NBS / IMF IFS |
| ECB / BOJ 资产负债表、政策利率 ECBDFR / SONIA / SOFR / IORB / EFFR / 贴现窗 | **做** | FRED 镜像 |
| 利率波动 MOVE | **做** | Yahoo `^MOVE` |
| HY OAS（BAMLH0A0HYM2）、汇率 DEXJPUS/DEXCHUS（M2 折美元用） | **做** | FRED |
| 稳定币总市值（链上美元流动性） | **做** | DefiLlama `stablecoincharts/all` |
| 交易所合约 OI / 成交（BTC） | **做** | OKX `rubik/stat/contracts/open-interest-volume` |
| Crypto Fear&Greed | 复用 | 已在 `market_data/sentiment/CRYPTO_FNG.csv`（`quant.data.sentiment`） |
| 预测市场：下次 FOMC 降息概率 | **做（尽力）** | Polymarket Gamma+CLOB（按 slug 拼接，市场到期后换下一只） |
| ETF / 共同基金流量（ICI、EPFR）、TIC 跨境流、外汇成交量（BIS 三年一次） | **不做** | ICI 直链超时 / EPFR 付费 / TIC 无稳定 CSV；记 backlog |
| Binance OI 本地 | 不做 | 本地 451，已有 Vision 线 |

## 2. 设计

### 2.1 数据契约：扩 `MacroSeries`，不另起 store

新增字段（全部有默认值，旧行为逐字节不变）：

```python
@dataclass(frozen=True)
class MacroSeries:
    ...
    dbnomics: str | None = None     # "PROVIDER/DATASET/SERIES"
    defillama: str | None = None    # "stablecoins_total"
    okx_stat: str | None = None     # "BTC:oi" | "BTC:vol"
    polymarket: str | None = None   # 拼接规则标签，如 "fed_cut_next"
    freq: str = "D"                 # D / W / M
    pub_lag_bdays: int = 1          # 发布滞后（工作日），PIT 对齐用
    group: str = ""                 # liquidity / money / rates / vol / credit / crypto / sentiment / prediction
    country: str = "US"
```

新 `MacroSource` 适配器（`src/quant/data/macro/sources/`）：
`fred_csv_src.FredCsvSource`（无 key 最新值；ALFRED 仍是 vintage 通道）、
`dbnomics_src.DBnomicsSource`、`defillama_src.DefiLlamaStablecoinSource`、
`okx_stat_src.OKXContractStatSource`、
`polymarket_src.PolymarketFedSource`。全部接入 `default_macro_source()` 复合链；
每个只认领 catalog 里带自己字段的 id，其他 id 跳过（既有约定）。

**PIT 统一**：`macro_pit_panel(series, dates, *, lag_days=1, lags: Mapping[str,int]|None=None)`
增加按列滞后；`catalog.pub_lags(ids)` 从 catalog 读；`MacroProvider` 默认传 catalog 滞后
（M2 类 `pub_lag_bdays≈20`，H.4.1 类 1，CN NBS 类 12）。这修掉「月度宏观量按 1 日滞后」的
隐性前视，是本次 data-contract unify 的核心。

数据契约 YAML：`config/data_contracts/macro_flow.yaml`（stage=raw，path=`market_data/macro/{id}.csv`，
pit=true 但注明「latest-revised + 发布滞后，非 vintage」）。

### 2.2 特征面板 `quant.macroflow.features`

纯 pandas、因果。输入 `macro_panel(ids)` 宽表，输出 `dates × features`：

- **净流动性**：`US_NET_LIQ = WALCL − WTREGEN − RRPONTSYD`；4w/13w 变化 z；`WRESBAL` 13w z。
- **全球 M2（美元计）**：`M2_US + M2_EA/EURUSD⁻¹ + M2_JP×JPYUSD + M2_CN×CNYUSD`；yoy、3m Δ 的 252d z。
- **融资压力**：`SOFR − IORB`、`EFFR − IORB`、TGA 13w Δ。
- **利率/信用/波动**：term spread、MOVE z、VIX z、VVIX/VIX、HY OAS z、credit proxy、DVOL z。
- **美元**：DXY 21d 收益、z。
- **crypto 流动性**：稳定币市值 30d Δ z、OKX OI 30d Δ z、F&G（sentiment store）、funding（已有）。
- **持仓**：COT 净持仓 z（S&P、10Y、USD、BTC；`as_of_daily`）。
- **预测市场**：`PM_FED_CUT_NEXT` 水平与 5d Δ。

统一规范：所有水平型先做 log-diff 或 z（252d），再 PIT 滞后；NaN 前向填充 ≤ 各自 freq 上限。

### 2.3 目标 `quant.macroflow.targets`

「资金流向」的可交易代理（前瞻 h=21 个交易日，non-overlap 评估）：
`SPX`、`EEM−SPX`（EM vs US）、`BTC−SPX`（crypto vs equity）、`ΔUST10Y`（债）、`DXY`、
`HYG−LQD`（信用 risk appetite）；以及 `fwd_rv_SPX`（波动率定律对照）。

### 2.4 模型 `quant.macroflow.model` + `train`

- 基线 `ridge`（`quant.model.rolling_ridge` 复用）、`lightgbm`（深度 ≤ 3）、`mlp`（torch，2×64，
  dropout，早停；`device` 字符串同 `quant.sit.TrainConfig` 约定）。
- 滚动起点：训练 ≥ 8 年起，逐年扩展，年频重训；每年 OOS 预测拼接。
- 指标：OOS R²、IC(Spearman)、方向命中率、按 target/模型矩阵；**诚实 n_trials = 模型数 × 特征集数**。
- 闸门：把 `sign(pred_SPX)` / `sign(pred_BTC)` 作为单资产择时信号进 `run_experiment`
  （family `macroflow_ml_timing`，stack=alpha，对照 buy&hold benchmark），ledger 记账。
- 产物：`artifacts/macroflow/{run_id}/metrics.json, preds.parquet, feature_importance.json,
  corr.json` + `latest.json` 指针；`research/macroflow/report.md`（脚本生成）。

### 2.5 CLI / 调度

`quant macroflow refresh [--start]`（拉新观测进 MacroStore，幂等）、
`quant macroflow train [--models ... --device cuda:0]`、`quant macroflow report`。
fornax：`scripts/fornax 'quant macroflow train --device cuda:0'`。

### 2.6 Web

后端 `src/quant/web/routers/macroflow.py`：
`GET /api/reports/macroflow/panel?features=...`（最新特征面板，`SeriesFrame`）、
`GET /api/reports/macroflow/latest`（最新模型预测、指标矩阵、相关热图）。
前端 `frontend/src/reports/macroflow/MacroflowPage.tsx`：四块卡片（净流动性与全球 M2 /
压力仪表 / 相关热图 / 模型 OOS 矩阵与最新预测），`refetchInterval: 60_000` 作拟实时。
registry + icon + queryOptions 各一行。

### 2.7 测试

- 每个新 source：离线 fixture 解析测试（镜像 `tests/data/macro/test_*_src.py` 同类）。
- `macro_pit_panel` 按列滞后：月度序列在 `pub_lag` 前不可见。
- features/targets：形状、因果（shift 后无未来值）、全球 M2 折算单位。
- train：小合成数据跑通 ridge+lgbm（torch 可选 skip）。
- web：TestClient 200 + 前端 Vitest 渲染。
- 纪律：不碰 raw 标记、`quant.data` 不 import `quant.experiment`。

### 2.8 非目标 / 明确假设

- 不做 ETF/EPFR/TIC 流（无免费稳定源）；不做 Glassnode 付费链上。
- 多国 M2 的 DBnomics 镜像有 1–6 个月滞后，`pub_lag_bdays` 按实测保守设置。
- 训练用 fornax **RTX 3090**（实测 8 张，无 H100）。
- 判决以 ledger 为准；REJECT 不影响监测页交付。

## 3. 2026-08-24 追加:评估协议改为 CPCV,学习器接缝上移

§2.4 的"年块滚动"是 v1 手写的单路径协议。判决落地后审视 ML 框架,发现仓内
`combinatorial_purged_split` / `cpcv_pbo` 从未被 src 调用——新模块没伸手拿已有能力。改动:

- 学习器接缝从 `macroflow.model`(私有)上移到 **`quant.model.learners`**,+`pcr`/`pls`,
  全 kind 支持 `sample_weight`;`quant.model.weights.uniqueness_weights` 提供 de Prado 权重。
- **`quant.experiment.cpcv_learn.cpcv_predict`** 成为 CPCV 的第一个真实调用方;
  `macroflow train` 默认 `--protocol cpcv`(路径分布 + 跨学习器 PBO),`yearly` 保留对照。
- 判据先写死后实测:降维 / 非重叠训练 / 种子集成三件主流缺件均不改判决 ⇒ 瓶颈是数据。
  CPCV 是双向 CV,其 IC 不与 walk-forward 直接可比(详见 `research/macroflow/README.md`)。
