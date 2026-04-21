# pytest

**官网**: https://docs.pytest.org/
**角色**: Python 事实标准测试框架。

## 为什么选

- 断言语法极简(用 `assert`,不用 `self.assertEqual`)
- 丰富的 fixture 机制,`monkeypatch`、`tmp_path`、`caplog` 等开箱即用
- 生态庞大:`pytest-asyncio`(异步)、`pytest-cov`(覆盖率)

## 用在哪

```bash
uv run pytest                                  # 全跑
uv run pytest tests/test_cli.py                # 单文件
uv run pytest tests/test_cli.py::test_xxx      # 单用例
uv run pytest -k "ingest"                      # 关键字
uv run pytest -x                               # 第一个失败就停
uv run pytest --cov=quant                      # 覆盖率
```

## 本仓库配置

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"               # async 测试无需 @pytest.mark.asyncio
addopts = "-ra --strict-markers"    # 汇总 skip/xfail,严格 marker
```

## 关键点

- **不联网**:用 `unittest.mock.patch` 打桩(`tests/test_source_yfinance.py`、`test_source_ccxt.py` 里示范)
- **`tmp_path` fixture**:所有测试用临时 DuckDB,互不干扰
- **`monkeypatch.setenv` 的坑**:`settings()` 被 `lru_cache`,改环境后要 `settings.cache_clear()`,见 `tests/test_cli.py`
- **CliRunner**:Click 自带 `click.testing.CliRunner`,可以不起子进程就测 CLI
