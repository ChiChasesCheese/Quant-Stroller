## 2026-08-09 · quant.data 正门 + TYPE_CHECKING 耦合守卫 + 三条待切缝金样(qs-e1nu.20,#658)

- **变更**:`quant.data` 有正门了。150 文件的包此前 `__all__` 长度 1——没有接口,只有实现,
  于是每个调用方都伸手进子模块,内部文件布局全部变成承重结构。现在钉 17 个符号
  (`load_bars` / `ohlcv_panels` / `audit_bars` / `CsvBarStore` / `RawSource` +
  `RawUnavailableError` / `ensure_remote_baseline` / `SP500Universe` / `DataSource` 缝等),
  契约测试除存在性外还断言 **identity**(re-export 必须*就是*规范定义本身),并有反向的
  curated 断言防止过度导出。刻意不导出 `ingest()` 函数——它与子模块同名,包级绑定会让
  `from quant.data import ingest` 的返回值取决于导入顺序。
- **新增**:TYPE_CHECKING 耦合守卫(`tests/architecture/test_type_checking_coupling.py`)。
  `.importlinter` 的 `exclude_type_checking_imports = True` 开了个安静的洞:禁边塞进
  `if TYPE_CHECKING:` 就能让 `lint-imports` 变绿而耦合分毫未动。已实证——注入
  `data → experiment` 的类型级逃逸后 `lint-imports` 仍报 9 kept / 0 broken,本守卫红。
  禁边从 `.importlinter` 契约派生而非硬编码。现状零违规,故是棘轮而非修复。
- **新增**:三条待切缝的 digest 金样——`alpha→portfolio→book`、
  `strategy→execution→broker`、`data→macro`。既有集成测试断的全是不等式且输入随机,
  扛得过几乎任何重构;金样在冻结输入上钉住数字本身。
- **新增**:`tests/fixtures/macro_store/` 冻结 macro 切片(五条规范序列
  2019-01-02→2020-06-30,逐字节抄自 `market_data/macro/`)。**`data→macro` 此前没有数值
  守卫的原因就是仓里没有冻结 fixture**;窗口含 2019-08 曲线倒挂 + COVID 崩盘 + 平静期,
  使 `macro_risk_off_score` 真正走遍四档而非停在常数。刻意保留五条序列的日历不一致
  (NaN 洞被静默映射成「非 risk-off」),冻住它正是重点。
