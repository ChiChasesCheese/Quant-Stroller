# 快速开始

> 目标:5 分钟内装好环境、拉一份数据、跑一个回测。假设你会用命令行。不会金融没关系,先跑起来。

## 1. 装环境(一次性)

本项目用 [`uv`](https://github.com/astral-sh/uv) 管理依赖,**不用** `pip install`、不用手动建虚拟环境。

```bash
uv sync --extra dev --extra backtest --extra app
```

## 2. 跑通测试(确认环境 OK)

```bash
uv run pytest -q          # 全套测试,~8 秒
```

看到 `xxx passed` 就对了。

## 3. 拉一份数据

```bash
uv run quant ingest -s us.stock.AAPL --start 2020-01-01   # 美股苹果
uv run quant symbols                                       # 看本地有哪些数据
uv run quant show -s us.stock.AAPL -n 20                   # 看最近 20 根 K 线
```

> 仓库其实**已经预置**了一批清洗过的美股/ETF 日线(`market_data/`),很多时候你不用自己 ingest,直接读就行 —— 见[架构与数据流](concepts/architecture-and-data-flow.md)。

## 4. 跑一个回测

```bash
uv run quant backtest -s us.stock.AAPL --engine vbt --fast 20 --slow 50
```

这跑了一个最简单的"快慢均线交叉"策略,会打印 Sharpe、回撤等指标。不懂这些数字 → [交易 101](concepts/trading-101.md)。

## 5. 跑一个"框架级"实验(推荐的正经做法)

上面的 `quant backtest` 是个简单入口。**真正严谨的研究**要走强制关卡 `run_experiment`,它会自动检查数据干不干净、有没有偷看未来、Sharpe 经不经得起统计检验:

```bash
uv run python research/framework_demo.py
```

它会打印每道闸门的结果和最终判决(PASS/REJECT)。**为什么要这些闸门** → [为什么回测会撒谎](concepts/why-backtests-lie.md);**怎么写自己的实验** → [跑一个实验](guides/run-an-experiment.md)。

## 常用命令速查

```bash
# 测试 / 代码检查 / 类型检查
uv run pytest                  # 全套
uv run ruff check .            # 代码规范
uv run ruff format .           # 自动格式化(本项目用 ruff 当格式化器,不是 black)
uv run mypy src                # 严格类型检查

# 数据
uv run python -m scripts.seed_market_data   # 刷新基线日线数据
uv run quant scout --json                   # 实时抓研究/repo 灵感(arXiv + GitHub)
```

---

**下一步**:零基础先读 [交易 101](concepts/trading-101.md);想理解系统读 [架构与数据流](concepts/architecture-and-data-flow.md)。
