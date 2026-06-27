# 数据层泛化 · 基本面打头(SEC EDGAR)— 设计文档

日期:2026-06-27
状态:待 review
范围:数据层从"只有日线 OHLCV"泛化到**分模式 typed 家族 + 共享底座**,首个新模式 = **基本面(SEC EDGAR,免费 PIT)**。

## 1. 背景与目标

本框架已证明:流动美股上的简单价格因子(动量/反转/pairs/BAB)扣成本后基本被套利。**真 alpha 更可能藏在别人懒得搞的难数据里。** 基本面(财务报表 + 财报日)解锁 economically-backed 的方向:**质量、价值、SUE-PEAD**,且免费 point-in-time 源存在(SEC EDGAR)。

但当前数据层 `DataSource.fetch_bars → [ts,o,h,l,c,v]` 把"日线 OHLCV"写死,基本面进不来。本设计在**不重写**已有 bar 链路的前提下,加一个并行的基本面 typed 家族,并抽出模式无关的共享底座。

**目标**:用免费 PIT 基本面,在 `run_experiment` 上跑出第一个质量/价值因子,且全程不引入 lookahead。

## 2. 范围

**做(v1)**:`FundamentalSource`(EDGAR via edgartools)→ `FundamentalStore`(增量)→ PIT 对齐到交易日轴 → 基本面 quality 检查 → 版本化 artifact → `run_experiment` 接入(signal 看 PIT 对齐的基本面面板)→ **一个示范因子**(价值,如 earnings yield)跑通。源注册表替代硬编码 `default_source_for`。

**不做(backlog,明确记录)**:分析师一致预期(付费 → 一致预期口径 PEAD);广度(更多 bar 市场);期权/intraday 模式;OpenBB 适配器;非美股基本面。

## 3. 核心决策(brainstorming 定稿)

| # | 决策 | 结论 |
|---|---|---|
| 抽象形状 | (b) **分模式 typed 家族 + 共享底座** | bar 与基本面访问模式/PIT 语义/清洗差太多,强塞一个 Dataset 会漏抽象;但注册表/PIT 工具/quality/版本化/存储这些模式无关底座抽出来共享 |
| 数据源 | **SEC EDGAR** | 唯一免费**真 PIT**(保留 as-reported + 备案日)。已验证 `submissions` / `companyfacts` API 可用 |
| 依赖 | **edgartools(2404★,活跃)** 做取+解析 XBRL | 不自己啃 XBRL;我们只包薄适配器。**禁用其"最新财务"便捷方法**(重述值 = lookahead),只按 per-filing + 备案日取 |
| PIT 纪律 | 用 `filed_date` 当可用性锚 | 任何基本面值**绝不在其 `filed_date` 之前**对策略可见。保留同一财季的多版本(as-reported) |
| 解锁策略 | 质量 / 价值 / **SUE-PEAD** | 全部 EDGAR-only 可做(SUE 用公司自身历史算期望,不需分析师数据) |

## 4. 架构与组件

新增子包 `quant.data.fundamentals`;抽出 `quant.data.registry`;泛化 `quant.data.quality`;`experiment.harness` 加一个接入点。

### 4.1 `data/fundamentals/base.py` — 基本面 typed 家族契约
- **规范记录(long format)**:列 `ticker, cik, concept, period_end, fiscal_period, filed_date, value, form, unit`。同一 `(ticker, concept, period_end)` 可有多行(不同 `filed_date` = as-reported 版本)。
- `FundamentalSource` ABC:`fetch(tickers, concepts, start, end) -> DataFrame[规范记录]`。
- **依赖**:`quant.core.symbols`。

### 4.2 `data/fundamentals/edgar.py` — `EdgarFundamentalSource`
- **做什么**:包 edgartools。对每个 ticker→CIK,拉 companyfacts,展开成规范记录,**每条带 `filed_date`**。限速 ~10 req/s(EDGAR 要求,带 User-Agent)。
- **禁止**:调 edgartools 的 "latest financials" 便捷方法(那是重述/lookahead)。
- **去风险**:底层真相是 SEC `companyfacts` JSON(已验证:每条带 `filed`/`form`,极简)。edgartools 主要省"ticker↔CIK 映射 + XBRL 概念归一化";若其抽象不便,适配器可**直接打 companyfacts JSON**(更 PIT 透明)。plan 阶段二选一,接口不变。
- **依赖**:`edgartools`(新 `fundamentals` extra)、base。

### 4.3 `data/fundamentals/store.py` — `FundamentalStore`
- **做什么**:long-format 记录的增量存储(parquet/duckdb),键 `(ticker, concept, period_end, filed_date)`,幂等 upsert。`coverage` 记录已拉到的最新 `filed_date` → 只补新 filing。
- **依赖**:duckdb/pandas。复用现有 storage 模式。

### 4.4 `data/fundamentals/pit.py` — point-in-time 对齐(关键)
- `as_of_panel(records, dates, concept, *, mode="last_known") -> DataFrame[dates × tickers]`:对每个交易日 `d`,每只票取**`filed_date ≤ d` 的记录中**(`last_known`=最新备案的那版 / `first_announced`=首次公布的那版)的 `value`,前向填充到下次更新。
- **这是基本面 → 横截面研究面板的桥**:产出和价格 panel 同一 `dates × tickers` 轴,strategy 只看 as-of-known 值。
- **PIT 完整性是硬不变量**:任何值绝不出现在其 `filed_date` 之前。

### 4.5 `data/registry.py` — 源注册表
- `register(market_kind, mode, factory)` / `source_for(symbol, mode)`。替代 `ingest.default_source_for` 的硬编码 if/else。bar 源和基本面源都声明式注册。新源/新模式 = 注册一行。

### 4.6 泛化 `data/quality.py`
- 抽出**模式无关核心**:`Severity` / `GateResult` / report(已有)。
- `audit_bars`(已有)+ 新 `audit_fundamentals(records)`:缺失概念、陈旧(N 季无 filing)、单位一致性、符号 sanity、**PIT 完整性**(无值早于其 filed_date)、重述幅度 flag。

### 4.7 `experiment/harness.py` — 接入点(最关键的集成)
- 把 signal 契约从 `signal_fn(close)` 泛化成 **`signal_fn(bundle)`**,`bundle: dict[str, DataFrame]`(`{"close": ..., "earnings_yield": ..., ...}`,各为 PIT 对齐的 `dates × tickers` 面板)。
- `run_experiment(signal_fn, bundle, ...)`:`bundle` 取代裸 `close`。基本面面板由 `pit.as_of_panel` 预先 PIT 对齐到 close 的日轴后放进 bundle。
- **截断闸门同步泛化**:`truncation_invariance_gate` 截断 bundle 里**每个**面板到同一日期、重算,任一变化即 FAIL(基本面也不许偷看未来)。
- 迁移成本:现有 signal/测试从 `fn(close)` 改成 `fn(bundle)` 读 `bundle["close"]`(数量少,逐个改)。

### 4.8 版本化 artifact(复用)
- 基本面 PIT 面板走现有 `data.artifacts.build_artifact`(内容哈希 + manifest)。bulk 进 R2/gitignored,manifest 入 git。

## 5. 数据流

```
EdgarFundamentalSource.fetch(tickers, concepts)   # edgartools, per-filing + filed_date
  → FundamentalStore（增量 upsert long-format）
  → pit.as_of_panel(records, dates, concept)       # 备案日对齐 → dates×tickers,绝不偷看
  → audit_fundamentals（PIT 完整性等闸门）
  → build_artifact（版本化）
  → bundle = {"close": 价格panel, "earnings_yield": 基本面panel, ...}
  → run_experiment(signal_fn, bundle)              # 四道闸门(含泛化的截断闸门)→ verdict → ledger
```

## 6. 错误处理

- EDGAR 限速 → 适配器内节流;429/超时退避。
- 缺概念/无 filing → 空,quality 报告披露,不静默。
- **PIT 完整性违反**(值早于 filed_date)→ quality FAIL,实验判数据不可用。
- edgartools "latest" 便捷方法 → 代码层禁用(只走 per-filing 路径),review 把关。
- ticker↔CIK 映射缺失 → 该票进 `missing`,披露。

## 7. 测试

- `EdgarFundamentalSource`:用固定 EDGAR JSON fixture(不连网)→ 断言规范 schema + 每条 filed_date 保留 + 多版本 as-reported 都在。
- `pit.as_of_panel`:一条 filed_date=2024-05-01 的值,**2024-04-30 的面板里必须是 NaN**,2024-05-01 起才出现(PIT 完整性反例)。
- `audit_fundamentals`:构造缺失/陈旧/早于 filed_date 的样本 → 对应 FAIL。
- `registry`:注册 + 按 (market, mode) 取回。
- 集成:一个 earnings-yield 价值因子穿过 `run_experiment(bundle)` → 出 verdict;泛化的截断闸门抓住一个故意偷看未来 filing 的信号。

## 8. 范围与分期

**v1(本 spec)**:`fundamentals/{base,edgar,store,pit,quality}` + `registry` + harness `bundle` 泛化 + 一个示范价值因子跑通 + EDGAR fixture 测试。

**推迟**:SUE-PEAD(v1 后即可,EDGAR-only);分析师预期/options/intraday/OpenBB/广度/非美股 → backlog。

## 9. 第一个真正想要的产出

v1 跑通后,**用免费 PIT 基本面在 `run_experiment` 上正式验证质量/价值/SUE-PEAD**。这是"在某一个市场(美股)上找到一个真能赚钱策略"的最有希望的一枪 —— 机制清晰、数据别人懒得搞、且全程 PIT 不自欺。
