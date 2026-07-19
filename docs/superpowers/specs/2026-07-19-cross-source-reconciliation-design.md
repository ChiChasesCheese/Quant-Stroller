# 系统化跨源交叉验证 layer — design

**Date:** 2026-07-19
**Status:** planned (epic qs-m74; tickets filed)

## Problem

数据仓库现在把每个 vendor 当孤岛。但同一经济量常有多个独立源(US EOD: EODHD/Yahoo/FMP;
macro: EODHD/FRED;funding: binance/deribit;fundamentals: EDGAR/FMP),**跨源对账是抓 vendor
错误的最佳实践**——MO Kraft/PMI spinoff 与 WMT 3:1 拆股的复权污染就是靠"独立第二源不一致"暴露的。
基建其实已在:`quant.data.health.cross_source_reconcile`(收益率对齐、复权感知)、`detect_scale_break`
(^TNX ×10 类)、`reconcile_funding`(deribit)。缺的是**系统化 + 独立性纪律 + 接进监控**。

一次性验证已跑通(`research/xsource_us_eod_reconcile.py`):EODHD↔Yahoo 12 名,10/12 corr 1.00000,
**MO FAIL corr 0.99248/13 背离日**(spinoff 污染当场逮到)。本 epic 把它做成常态层。

## Design

### 核心原则(最佳实践)

1. **每域:1 canonical + N 个「真独立」corroborator**。独立性是铁律——`yfinance` 与 `yahoo_chart`
   共用 Yahoo 后端,**不算独立**,抓不到同源污染;EODHD 才是能抓 Yahoo 污染的独立源;FMP 是第三仲裁源。
2. **对账在收益率/事件对齐**(复权差异在除息/拆股/spinoff 日暴露),报 `corr` + `max|Δ|` + 背离日期;
   多源时 canonical 与每个 corroborator 两两对,**多数决**判 canonical 是否可疑。
3. **背离 = 谁错的信号,不是噪音**:三源里 canonical 与两个 corroborator 都不一致 → canonical 可疑;
   canonical 与一个不一致但与另一个一致 → 那个 corroborator 可疑。

### 引擎:`quant.data.reconcile`(域无关 runner)

```python
@dataclass(frozen=True)
class SourceRef:
    name: str
    fetch: Callable[[str], pd.DataFrame]  # code -> ts/close bars (同一 adjusted 基准)

def reconcile_domain(
    domain: str, canonical: SourceRef, corroborators: list[SourceRef],
    universe: list[str], **recon_kwargs,
) -> DomainReconcileReport: ...
```

- 对 universe 每个 code、每个 corroborator 跑 `cross_source_reconcile(canonical, corr)`,聚合成
  `DomainReconcileReport`(per-symbol per-pair verdict/corr/背离 + 域级 `n_flagged`/`suspects`)。
- **fetch 可注入** → hermetic 测试注入合成两源(一个含 spinoff-式复权错),断言背离被 flag、一致的过。
- 真用:`SourceRef("eodhd", EODHDEODSource(adjusted=True).fetch)`、`SourceRef("yahoo", yahoo_adj)`、
  `SourceRef("fmp", openbb_fmp_adj)`。

### 各域接入(独立源矩阵)

| 域 | canonical | 独立 corroborator | 票 |
| --- | --- | --- | --- |
| US EOD | EODHD adjusted | Yahoo(auto_adjust)、FMP | R1(收编 script)、R2(FMP) |
| macro | EODHD .GBOND/.INDX | FRED(ALFRED) | R3(注意单位缩放) |
| funding | binance_vision | deribit | R4(`reconcile_funding` 已在) |
| fundamentals | EDGAR as-reported | FMP | R5(依赖 R2) |

### 接进监控(R6)

- `warehouse_report` 状态页新增「交叉验证」节:各域 canonical↔corroborator 一致率 + 背离清单 + suspects。
- web `GET /api/reports/warehouse` 带上;`quant eodhd-health` / 新 cron 抽样常态跑,背离置 WARN/FAIL。

### 第二源物化(R7)

对账只需**抽样**(几十名 × 一段历史),不必全量物化低价值 alt-data。fornax 常态拉 Yahoo/FMP/FRED 的样本
供 cron 对账(复用 openbb_archive/seed_macro 的 sample 模式)。

## 非目标

- 不把 Yahoo/FMP/FRED **全量**物化进 warehouse(它们是 corroborator 不是 SoT)。
- 不做自动"改数据"——对账只**告警 + 指认可疑源**,修复是人工/独立票。
- 不重写 `cross_source_reconcile`(收益率/复权感知的判据已对)。

## Verification(propshop 闸)

- 引擎 hermetic 测试:注入合成两源,断言 spinoff-式背离被 flag、一致源 verdict=ok。
- 各域接入至少一次真跑,结果入 research-log(MO 被逮到=已验证的自证)。
- scoped `pytest` + `ruff` + `mypy src` 绿;新 src 过 docsgov changelog/impact。
