# 参考:实验框架 API

> `quant.experiment` 包的接口速查。语义/动机见 [为什么回测会撒谎](../concepts/why-backtests-lie.md),用法见 [跑一个实验](../guides/run-an-experiment.md)。

## `quant.experiment.harness`

```python
run_experiment(
    signal_fn,           # Callable[[DataFrame], DataFrame]:价格面板 → 权重面板(严格因果)
    close,               # DataFrame:(日期 × 标的)收盘价
    *, family: str,      # 家族标签(查重/拥挤)
    lookback: int,       # 回看窗口(决定 embargo 大小)
    holding: int,        # 持有期
    n_trials: int,       # 扫了几组参数(Deflated Sharpe 用作多重检验分母)
    ledger_root: Path,
    periods_per_year=252, fee_bps=5.0, n_folds=5, exp_id=None,
) -> ExperimentResult
```

`ExperimentResult(exp_id, verdict, sharpe, gates, detail)`:`verdict` 是 `"PASS"`/`"REJECT"`(任何 blocking 闸门 FAIL → REJECT);`gates` 是 `list[GateResult]`。

## `quant.experiment.gates`

```python
GateResult(name, severity, message, detail)              # severity: quant.data.quality.Severity
truncation_invariance_gate(signal_fn, close, *, truncate=20, tol=1e-9)  # blocking:抓前瞻
data_quality_gate(close, *, max_abs_return=0.5)          # blocking:抓残留腐坏 tick
deflated_sharpe_gate(returns, n_trials, *, min_prob=0.95, periods_per_year=252)  # blocking
crowding_warn(family_tag, *, root, threshold=5)          # advisory:家族拥挤
```

## `quant.experiment.stats`

```python
probabilistic_sharpe_ratio(sr, n_obs, sr_benchmark=0.0, skew=0.0, kurt=3.0) -> float
expected_max_sharpe(n_trials, trials_sr_std) -> float
```

## `quant.experiment.capacity`(容量 / 换手 / 衰减 — F4)

DSR/PBO 只答"edge 统计上真不真";一个资本配置者还会问三件事——**换手**(效率随换手下降而超线性上升)、**容量**(能装多少钱才被自身冲击吃掉边际,"$0.8@$5B 胜过 $1.5@$100M")、**衰减**(OOS 里 edge 在不在褪色,alpha-zoo 的"衰减检验是最后一闸")。高夏普但小容量、快衰减的信号,不该越级压过又稳又能装的。

```python
from quant.experiment import annual_turnover, capacity_usd, sharpe_decay, decay_gate

annual_turnover(weights, *, periods_per_year=252) -> float
#   年化单边换手 = 每期 0.5·Σ|Δw| 的均值 × ppy(恒定 book=0,每期全换≈1.0/期)。

capacity_usd(weights, adv, *, participation=0.10) -> float
#   最大 NAV,使每只票每期成交额 NAV·|Δw| ≤ participation×ADV;受"最细的那只票"约束。

sharpe_decay(returns, *, periods_per_year=252, min_ratio=0.5) -> dict
#   {first_half_sharpe, second_half_sharpe, decay_ratio, is_decaying};前半为正、后半不足其 min_ratio → is_decaying。

decay_gate(returns, *, min_ratio=0.5, blocking=False, periods_per_year=252) -> GateResult
#   OOS 衰减闸:默认 advisory(WARN),blocking=True 时 FAIL;和 DSR/PBO 并列在漏斗里。

deployability_metrics(weights, bundle, *, periods_per_year=252) -> dict
#   把上面几个打包:{annual_turnover, decay{...}} 恒有;bundle 带 volume 时加 capacity_usd。
#   已接进 promote():每个 PromotionResult 带一个 deployability 字段(见下)。
```

这几个指标让 promotion 排序从"只看夏普"升级为"**容量 × 净 edge × 不衰减**"。**已 rollout**:`promote()` 对每个候选调 `deployability_metrics`,把结果挂在 `PromotionResult.deployability` 上;也可从 CLI 一把跑 `quant factor-report`(见 [因子风险模型](factor-risk-model.md))。见 `tests/test_capacity.py` / `tests/test_promotion.py`。

## `quant.experiment.splits`

```python
purged_embargo_split(index, *, n_folds=5, embargo) -> list[tuple[DatetimeIndex, DatetimeIndex]]
# 扩张窗口 + 每个测试段前留 embargo 禁运间隔(防特征跨界偷看)
```

## `quant.experiment.ledger`

```python
record(row: dict, *, root: Path) -> Path        # 写 root/<exp_id>.parquet(一条一文件)
load_ledger(root: Path) -> DataFrame            # DuckDB 只读 glob,可查询
```

## `quant.data.artifacts`

```python
clean_panel(close, *, max_abs_return=0.5, reversal_tol=0.5) -> (DataFrame, int)  # spike-reversal 清洗
build_artifact(close, *, name, root, extra=None) -> dict   # 清洗 + 内容哈希 + 写 manifest
load_artifact(name, version, *, root) -> DataFrame
```
