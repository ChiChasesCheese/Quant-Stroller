# pydantic & pydantic-settings

**官网**: https://docs.pydantic.dev/
**角色**: 运行时类型校验 + 环境变量加载。

## 为什么选

- 行业标准的 Python 数据模型库
- v2 用 Rust 重写,速度快一个数量级
- `pydantic-settings` 专管从 `.env` / 环境变量读配置

## 用在哪

**`pydantic`**:`src/quant/core/types.py`
- `Bar`、`Tick`、`Order`、`Position`、`Account` 全是 `BaseModel`
- `OrderSide`、`OrderType`、`OrderStatus` 是 `StrEnum`
- 字段类型严格校验(例如 `qty: float`,传 `"1"` 会被强转或拒绝)

**`pydantic-settings`**:`src/quant/config.py`
- `Settings(BaseSettings)` 从 `.env` 读所有配置
- 每个字段有默认值 → 缺环境变量不会报错

## 关键点

- **`model_config = SettingsConfigDict(env_file=".env", ...)` 指定 .env 位置**
- **`settings()` 被 `lru_cache(maxsize=1)`**:测试里改环境后要 `settings.cache_clear()`
- **Pydantic 模型可直接 JSON 序列化**:`order.model_dump()` → dict,`order.model_dump_json()` → str
- **mypy 天然支持**:字段类型即类型注解,自动推断
