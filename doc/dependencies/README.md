# 依赖简介

每个文件说明一个主要依赖:它是干什么的,我们为什么选它,用在哪一层,以及关键 API 入口。

## 工具链
- [uv](uv.md) —— 包管理 / 虚拟环境
- [ruff](ruff.md) —— linter + formatter
- [mypy](mypy.md) —— 静态类型检查
- [pytest](pytest.md) —— 单元测试

## 数据
- [pandas & numpy](pandas_numpy.md) —— 数据结构基石
- [pydantic](pydantic.md) —— 类型化数据模型
- [duckdb](duckdb.md) —— 嵌入式 OLAP 数据库
- [pyarrow](pyarrow.md) —— Parquet / 列式内存
- [exchange-calendars](exchange_calendars.md) —— 交易日历
- [loguru](loguru.md) —— 日志
- [click](click.md) —— CLI 框架

## 市场 / 交易
- [yfinance](yfinance.md) —— 免费美股数据
- [ccxt](ccxt.md) —— 加密交易所统一 SDK
- [alpaca-py](alpaca_py.md) —— Alpaca 美股 + 加密

## 回测 / 研究
- [backtrader](backtrader.md) —— 事件驱动回测
- [vectorbt](vectorbt.md) —— 向量化回测
- [quantstats](quantstats.md) —— 绩效报告
- [qlib](qlib.md) —— 因子 + ML 研究(可选)

## 调度 / UI
- [prefect](prefect.md) —— 任务编排
- [streamlit + plotly](streamlit.md) —— Dashboard
