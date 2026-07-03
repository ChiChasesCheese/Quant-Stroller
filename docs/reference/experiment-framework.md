# 参考:实验框架 API

> `quant.experiment` 包的接口速查。语义/动机见 [为什么回测会撒谎](../concepts/why-backtests-lie.md),用法见 [跑一个实验](../guides/run-an-experiment.md)。

![two-gate-funnel](../diagrams/two-gate-funnel.drawio)

## `quant.experiment.harness`

```python
run_experiment(
    signal_fn,           # Callable[[dict[str, DataFrame]], DataFrame]:数据 bundle → 权重面板(严格因果)
    bundle,              # dict[str, DataFrame]:键控面板,至少含 "close"(日期 × 标的);signal_fn 收到的是这个 dict
    *, family: str,      # 家族标签(查重/拥挤)
    lookback: int,       # 回看窗口(决定 embargo 大小)
    holding: int,        # 持有期
    n_trials: int,       # 扫了几组参数(Deflated Sharpe 用作多重检验分母)
    ledger_root: Path,
    periods_per_year=None,   # None → 由 market= 的交易日历推断(否则回落 252)
    fee_bps=5.0, n_folds=5, exp_id=None,
    construct=None,          # 可选:权重后处理钩子(MarketStructure / 宏观 overlay 等)
    engine=VectorEngine(),   # BacktestEngine(默认向量化研究引擎)
    market=None, declared_mode=None, hedge_cols=(),  # 市场结构感知(trade_mode 闸门 + 自动年化)
) -> ExperimentResult
```

`ExperimentResult(exp_id, verdict, sharpe, gates, detail)`:`verdict` 是 `"PASS"`/`"REJECT"`(任何 blocking 闸门 FAIL → REJECT);`gates` 是 `list[GateResult]`。

内部流程(每个回测都必过这条关卡链):

![run-experiment-flow](../diagrams/run-experiment-flow.drawio)

命名 `market=` 时,上图「组装信号」这一步会因果地施加该市场的结构约束(A股 T+1 / ±涨跌停 / 无做空;US/crypto/FX 为 no-op),而 `trade_mode` 闸判的是**约束前**的意图方向:

![market-structure-enforce](../diagrams/market-structure-enforce.drawio)

## `quant.experiment.gates`

```python
GateResult(name, severity, message, detail)              # severity: quant.data.quality.Severity
truncation_invariance_gate(signal_fn, bundle, *, truncate=20, tol=1e-9)  # blocking:抓前瞻(对 dict bundle 截断重算)
data_quality_gate(close, *, max_abs_return=1.0)          # blocking:单日 |return|>100%(价格翻倍)判残留腐坏
deflated_sharpe_gate(returns, n_trials, *, min_prob=0.95, periods_per_year=252)  # blocking
crowding_warn(family_tag, *, root, threshold=5)          # advisory:家族拥挤
```

## `quant.experiment.stats`

```python
probabilistic_sharpe_ratio(sr, n_obs, sr_benchmark=0.0, skew=0.0, kurt=3.0) -> float
expected_max_sharpe(n_trials, trials_sr_std) -> float
# Lo(2002)序列相关修正的年化(naive √q 假设 iid;正自相关→真年化 Sharpe 更低):
sharpe_annualization_factor(returns, q) -> float   # η(q)=q/√(q+2Σ(q-k)ρ_k);iid→√q
lo_annualized_sharpe(returns, q) -> float          # 周期 Sharpe × η(q)
# 反推门槛三条腿(固定两轴解第三轴):
breakeven_sharpe(n_trials, n_obs, *, min_prob=0.95, periods_per_year=252) -> float   # 解 Sharpe(不可达→inf)
max_trials(sr, n_obs, *, min_prob=0.95, periods_per_year=252, cap=100000) -> int     # 解 N
minimum_backtest_length(n_trials, sr, *, periods_per_year=1.0) -> float              # 解 T(年);sr<=0→inf
# PSR 的样本长度反演(单策略对基准显著需多少观测,考虑 skew/kurt;≠ minBTL 的多重检验角度):
minimum_track_record_length(sr, sr_benchmark=0.0, *, prob=0.95, skew=0.0, kurt=3.0) -> float
# 一站式诚实总报告(把上面这些跑成一个判决):
honesty_report(returns, *, n_trials=1, periods_per_year=252, prob=0.95) -> HonestyReport
# HonestyReport(n_obs, observed_years, naive_sharpe, lo_sharpe, psr, required_years,
#               haircut_ratio, surviving_sharpe, significant)
# Harvey-Liu 逐检验 Bonferroni 折价(非线性):
haircut_sharpe(observed_sr, n_obs, n_tests, *, periods_per_year=252) -> HaircutResult
# HaircutResult(haircut_sharpe, haircut_ratio, adjusted_pvalue, adjusted_tstat)
```

## `quant.experiment.splits`

```python
purged_embargo_split(index, *, n_folds=5, embargo) -> list[tuple[DatetimeIndex, DatetimeIndex]]
# 扩张窗口 + 每个测试段前留 embargo 禁运间隔(防特征跨界偷看)
combinatorial_purged_split(index, *, n_groups=6, n_test_groups=2, embargo) -> list[CombinatorialSplit]
# CPCV(AFML ch.12):C(N,k) 切分,把 OOS 变成 C(N-1,k-1) 条路径分布
# CombinatorialSplit(train, test, test_groups)
n_backtest_paths(n_groups, n_test_groups) -> int   # = C(N-1, k-1),CPCV 重建的路径数
reconstruct_cpcv_paths(index, splits, oos_by_split) -> list[pd.Series]
# 把每个切分的 OOS 片段拼回 C(N-1,k-1) 条全样本路径(每条覆盖全样本一次)→ 指标分布喂 PBO/DSR
```

## `quant.experiment.ledger`

```python
record(row: dict, *, root: Path) -> Path        # 写 root/<exp_id>.parquet(一条一文件)
load_ledger(root: Path) -> DataFrame            # DuckDB 只读 glob,可查询
```

## `quant.data.artifacts`

```python
clean_panel(close, *, hard_return=1.0, max_hard_per_ticker=2, max_abs_return=0.5, reversal_tol=0.5) -> (DataFrame, int, list[str])  # 清洗后的面板 + 修正单元格数 + 受影响标的
build_artifact(close, *, name, root, extra=None) -> dict   # 清洗 + 内容哈希 + 写 manifest
load_artifact(name, version, *, root) -> DataFrame
```
