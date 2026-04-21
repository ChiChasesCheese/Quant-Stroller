# Prefect

**官网**: https://docs.prefect.io/
**角色**: Python 原生任务编排(DAG + 调度 + 监控)。

## 为什么选

- 比 Airflow **轻得多**:不用独立 Postgres / Scheduler / Webserver,单机开箱即用
- Python 原生:flow / task 就是带装饰器的函数,IDE 友好
- 内置重试、超时、并发、间歇运行、Cron 调度
- 有 UI 看任务状态(本地 `prefect server start`)

## 用在哪

**`src/quant/scheduler/flows/daily.py`**:

```python
from prefect import flow, task

@task
def fetch_bars(symbol): ...

@task
def generate_signals(bars): ...

@task
def place_orders(signals, broker): ...

@flow(name="daily-signal")
def daily_signal_flow(symbols):
    for sym in symbols:
        bars = fetch_bars(sym)
        sigs = generate_signals(bars)
        place_orders(sigs, broker)
```

运行:`uv run python -m quant.scheduler.flows.daily`。

## 关键点

- **版本锁在 2.x**:`"prefect>=2.19,<3"`,Prefect 3.x 改动大,未验证
- **属于 `[app]` 可选组**
- **本地 dev**:直接 `python -m ...` 跑即可,不必起 server
- **生产**:`prefect server start` 起 UI,`prefect deployment build` + `prefect agent` 做定时调度
- **日志集成 loguru**:Prefect 的 `get_run_logger()` 和 loguru 不冲突,需要可并用
