# click

**官网**: https://click.palletsprojects.com/
**角色**: CLI 框架。

## 为什么选

- 声明式(装饰器),比 `argparse` 干净
- 自动生成 `--help`
- 自带 `click.testing.CliRunner`,CLI 能在测试里跑而不起子进程

## 用在哪

**`src/quant/cli.py`** —— 定义整个 `quant` CLI:

```python
@click.group()
def cli(): ...

@cli.command()
@click.option("--symbol", "-s", required=True)
def ingest(symbol: str, ...): ...
```

`[project.scripts] quant = "quant.cli:main"` 注册了 `quant` 可执行入口。

## 关键点

- **subcommand 组**:`@click.group()` + `@cli.command()` 做多级命令
- **类型校验**:`click.Choice(["vbt", "bt"])`、`click.INT`、`click.FLOAT`
- **`click.echo(...)`** 代替 `print`,支持颜色和重定向
- **测试**:
  ```python
  from click.testing import CliRunner
  result = CliRunner().invoke(cli, ["ingest", "-s", "us.stock.AAPL"])
  assert result.exit_code == 0
  ```
