# ruff

**官网**: https://docs.astral.sh/ruff/
**角色**: Linter + Formatter(替代 flake8 + black + isort + pyupgrade 等一众工具)。

## 为什么选

- Rust 实现,全量检查几毫秒
- 一把工具覆盖格式化 + lint + import 排序 + 语法升级
- 配置集中在 `pyproject.toml`,无需额外文件

## 用在哪

```bash
uv run ruff check .        # lint
uv run ruff format .       # 格式化(替代 black)
```

推荐 pre-commit 或 IDE 上装 ruff 插件。

## 本仓库配置

见 `pyproject.toml`:

```toml
[tool.ruff]
line-length = 100
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "N", "UP", "B", "SIM", "RUF"]
# E/W 风格、F pyflakes、I isort、N 命名、UP pyupgrade、
# B bugbear、SIM simplify、RUF ruff 自己的规则
ignore = ["E501"]          # 行宽让 formatter 管

[tool.ruff.format]
quote-style = "double"
```

## 关键点

- **formatter 的自动排版不要逆转**:长参数列表、多行 import 会被拆成标准形式,属于有意设计
- **ignore 单行**: `# noqa: B008`(具体规则名)
