# 参考:内部 Alpha League

> **已退役(2026-08-16,qs-6yyk.3)**:模块 alpha_league 已从 `quant.experiment` 删除——它只被 façade 再导出,research/scripts 零消费者。本页保留为设计记录;下面的 API 名不再可 import。

> alpha_league —— Citadel Alpha League / WorldQuant 弱信号组合哲学的
> propshop 版(G2.5 / qs-1yp.7)。vault 已是信号共享工件库;本模块补上**目录 → 相关矩阵 →
> 一键喂 ensemble / gate_book** 的组合入口。不另起平行 vault API。

## 一句话

jungle / qlib 挖矿经 `save_zoo` 落 vault → **浏览 meta 目录** → 看收益流相关矩阵 →
低相关幸存者一键进 `ensemble_signals`(因子权重面板)或 `gate_book`(策略收益 pod)。

## 设计图

```mermaid
flowchart LR
  V["vault meta<br/>factors + strategies"] --> C["signal_catalog"]
  V --> R["strategy_corr_matrix<br/>/ factor_corr_matrix"]
  R --> S["select_low_corr<br/>|corr| ≤ max_corr"]
  S --> E["feed_ensemble<br/>→ ensemble_signals"]
  S --> G["feed_gate_book<br/>→ gate_book"]
```

## API

```python
from quant.experiment import (
    signal_catalog,
    strategy_corr_matrix,
    select_low_corr,
    feed_ensemble,
    feed_gate_book,
)

# 1) 内部信号目录(只读 meta.json,不加载 parquet 载荷)
cat = signal_catalog(root=vault_root)  # columns: signal_id/kind/family/name/...

# 2) 策略收益流相关矩阵(equity → pct_change)
corr = strategy_corr_matrix(root=vault_root)
kept = select_low_corr(corr, max_corr=0.4)

# 3a) 一键喂 pod book 闸门(省略 strategy_ids → 自动低相关过滤)
res = feed_gate_book(root=vault_root, max_corr=0.4, n_trials=1, window=252)

# 3b) 一键喂弱信号集成(省略 factor_ids → 按信号收益流相关过滤)
book = feed_ensemble(asset_returns, root=vault_root, max_corr=0.4, window=252)
```

| 函数 | 作用 |
|---|---|
| `signal_catalog` | vault meta 目录(`kind`∈{factor,strategy});空库 → 稳定空表 |
| `strategy_corr_matrix` / `load_strategy_returns` | 策略净值 → 日收益相关 |
| `factor_corr_matrix` / `factor_weight_panels` | 因子面板 → 分位权重 → 信号收益相关(需资产 `returns`) |
| `select_low_corr` | 贪心去冗余(|corr| > `max_corr` 的 twin 丢弃) |
| `feed_gate_book` | vault strategies →(可选过滤)→ `gate_book` |
| `feed_ensemble` | vault factors → 分位权重 →(可选过滤)→ `ensemble_signals` |

## 边界

- **不**替代 `gate_vault_factor`(单因子进 `run_experiment`);League 是**组合层**入口。
- diversifier 验收仍是 |corr|<0.4 **且** standalone Sharpe≥0.5(见 [metrics](metrics.md))——
  `select_low_corr` 只做相关过滤,强度仍由 `gate_book` / DSR 判决。
- 因子 → 权重复用 `vault_gate.panel_signal`(与单因子闸同一分位书契约)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [信号集成](signal-ensembling.md) · [能力速查](capabilities.md) |
| 下游 | [Pod book](../architecture/citadel-pod-book.md) · [多策略平台](../concepts/citadel-multi-pod-platform.md) |
| 同域 | [HF×AI gap 计划](../architecture/hf-ai-gap-plan.md) · [qlib 实验室](../deep/qlib-alpha-lab.md) |
