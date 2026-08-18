## 2026-08-17 · 小研究包迁出 src:sit / sentiment / Grinold 四模块(qs-6yyk.13,#690)

- **迁移**:`quant.sit`(876 LOC,7 文件,torch 在 src 里唯一的落点)迁到
  `research/sit_reproduction/sit/`,作为 `reproduce.py` 的同级包(相对导入)。ledger
  family `sit` 3/3 REJECT,唯一消费方本就是 `research/sit_reproduction/reproduce.py`;
  删除 `pyproject.toml` 里 `quant.sit.model`/`quant.sit.train` 的 2 条 mypy override。
- **迁移**:`quant.sentiment`(126 LOC,4 个纯函数,0 src 消费方)并入
  `quant.macro.indicators`(它本就依赖后者的 `rolling_z`);包删除,测试改名到
  `tests/macro/test_macro_sentiment_indicators.py`。`quant.data.sentiment`(采集层,
  同名前缀但是另一个包)未动。
- **迁移**:Grinold 四模块(`quant.alpha.{decay,orthogonalize,breadth,forecast}`,
  287 LOC)复核后发现审计有误——`orthogonalize.py` 的 `gram_schmidt_orthogonalize`
  被 `quant.alpha.earnings_preannouncement_v2` 真实调用(非 docstring),**不迁**;
  `decay`/`breadth`/`forecast`(0 src 消费方、无 ledger family、唯一消费方
  `research/grinold_pipeline_e2e.py`)按 research/README 代码区扁平约定迁到
  `research/grinold_{decay,breadth,forecast}.py`。`quant.alpha.__init__.__all__`
  移除对应再导出;两个集成测(`test_full_pipeline_integration.py` /
  `test_alpha_to_book_integration.py`,后者是 `docs/reference/glossary.md` 里 TC
  实测结论的出处)改从 `research.*` 导入,断言原样保留,不是删测试换绿灯。
- **新增**:`tests/probes/test_qs_6yyk_13.py` —— 三组迁移的永久回归探针(#690)。
