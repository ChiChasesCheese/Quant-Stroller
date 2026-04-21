# uv

**官网**: https://docs.astral.sh/uv/
**角色**: Python 包管理 + 虚拟环境 + 项目执行器(替代 pip / poetry / virtualenv / pipx)。

## 为什么选

- Rust 实现,比 pip / poetry 快几十倍
- 原生支持 `pyproject.toml` 和 lockfile(`uv.lock`)
- `uv run <cmd>` 在项目环境里直接跑命令,不用手动激活 venv
- 2025 年起已成 Python 新项目主流选择

## 用在哪

整个开发 / CI / 运行链路都走 `uv`:

```bash
uv sync --extra dev --extra backtest --extra app   # 装所有依赖 + 可选组
uv run pytest                                       # 跑测试
uv run quant ingest ...                             # 跑 CLI
uv run streamlit run ...                            # 跑面板
```

## 关键点

- **lockfile 提交**:`uv.lock` 入 git,保证 CI / 他机器拿到一模一样的依赖版本
- **extras 分组**:`[project.optional-dependencies]` 把重依赖(torch、qlib)隔离,按需装
- **workspace**:未来拆多包时用 `[tool.uv.workspace]`,当前单包就够了

## 常用命令

```bash
uv sync                              # 同步依赖到 .venv
uv sync --extra dev                  # + dev 组
uv add <pkg>                         # 加依赖(会改 pyproject.toml 和 lock)
uv remove <pkg>                      # 删依赖
uv run <cmd>                         # 在 venv 里跑命令
uv python install 3.11               # 装解释器
uv lock --upgrade-package <pkg>      # 升级单个包
```
