# loguru

**官网**: https://loguru.readthedocs.io/
**角色**: Python 日志库。

## 为什么选

- 开箱即用:一行 `from loguru import logger; logger.info("...")`,零配置
- 彩色输出 + 自动旋转 + 结构化
- 比标准库 `logging` 的 handler/formatter 套娃好用太多

## 用在哪

全仓任何需要打日志的地方:

```python
from loguru import logger
logger.info("Fetched {} bars", len(df))
logger.warning("Empty response for {}", symbol)
```

CLI 入口(`cli.py`)统一配置 sink 到 stderr,用 `QUANT_LOG_LEVEL` 环境变量控制级别。

## 关键点

- **级别**:`TRACE < DEBUG < INFO < SUCCESS < WARNING < ERROR < CRITICAL`
- **上下文绑定**:`logger.bind(symbol=sym).info("...")` 把字段附在结构化日志里
- **输出文件**:`logger.add("logs/app.log", rotation="10 MB", retention="30 days")`
- **多线程/异步安全**
