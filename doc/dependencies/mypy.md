# mypy

**官网**: https://mypy.readthedocs.io/
**角色**: Python 静态类型检查器。

## 为什么选

- 行业事实标准
- 对 Pydantic 支持好(配合 `pydantic.mypy` 插件)
- `strict = true` 一键全家桶:不允许无类型函数、禁止隐式 Any、等等

## 用在哪

```bash
uv run mypy src
```

CI 应作为 gate。

## 本仓库配置

```toml
[tool.mypy]
python_version = "3.11"
strict = true                      # 全部严格规则
warn_unused_ignores = true
disallow_untyped_defs = true       # 所有函数必须有类型注解
ignore_missing_imports = true      # 三方库无 stub 的不报错
```

## 关键点

- **所有新公开函数必须有类型注解**。测试辅助可以用 `# type: ignore[no-untyped-def]`
- **Pydantic 模型直接享有类型检查**:字段类型即运行时校验 + 编译时类型
- **第三方无 stub**:`ignore_missing_imports = true` 已打开,不会因缺 stub 报错
- **Pyright / Pylance**:IDE 用 Pyright 也可以,配置迁移容易
