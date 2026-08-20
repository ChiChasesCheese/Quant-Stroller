## 2026-08-17 · 小研究包迁出 src:sit / sentiment(qs-6yyk.13,#690)

- **迁移**:`quant.sit`(876 LOC,7 文件,torch 在 src 里唯一的落点)迁到
  `research/sit_reproduction/sit/`,作为 `reproduce.py` 的同级包(相对导入)。ledger
  family `sit` 3/3 REJECT,唯一消费方本就是 `research/sit_reproduction/reproduce.py`;
  删除 `pyproject.toml` 里 `quant.sit.model`/`quant.sit.train` 的 2 条 mypy override。
- **迁移**:`quant.sentiment`(126 LOC,4 个纯函数,0 src 消费方)并入
  `quant.macro.indicators`(它本就依赖后者的 `rolling_z`);包删除,测试改名到
  `tests/macro/test_macro_sentiment_indicators.py`。`quant.data.sentiment`(采集层,
  同名前缀但是另一个包)未动。
- **范围收窄**:Grinold 四模块(`quant.alpha.{decay,orthogonalize,breadth,forecast}`,
  287 LOC)原计划迁 decay/breadth/forecast 三个到 `research/grinold_*.py`(仅
  `orthogonalize` 因 `earnings_preannouncement_v2` 的真实消费而留 src)。用户新判据
  (2026-08-18):静态「零 importer」不等于「没用」——agent 常临场用工具取结果、不留档式
  import,收缩只准删 RETIRED / OUTDATED / DUPLICATE,工具箱模块不迁出 `quant.*` 命名空间。
  Grinold 四模块因此**全部回退**,原样留在 `quant.alpha`,`__all__` 不变,两个集成测
  (`test_full_pipeline_integration.py` / `test_alpha_to_book_integration.py`)的
  `quant.alpha.*` 导入不变。
- **新增**:`tests/probes/test_qs_6yyk_13.py` —— sit/sentiment 两组迁移的永久回归探针
  +Grinold 四模块「原地不动」的阳性对照(#690)。
