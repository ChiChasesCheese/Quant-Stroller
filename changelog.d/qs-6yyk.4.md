## 2026-08-17 · review 包收敛:单一前门 + bd_cli 去重(qs-6yyk.4,#687)

- **删除**:`quant.review.commands`(click 转发层,5 条 `quant review-*` 命令只是 argv
  拼装再转发给 `python -m quant.review`)——保留 argparse 前门(pure-stdlib 是设计目标,
  `tests/review/test_review_module.py` 硬闸),`.claude/skills` + docs 全部改用
  `python -m quant.review <sub>`。CLI help golden 同步重生成
  (`N_ROOT_ENTRIES` 38→33,`N_HELP_SCREENS` 44→39)。
- **修复**:`quant.review.bd_cli` 与 `quant.core.bd_cli` 是字节级近重复(仅差一行
  loguru warning)——`core/bd_cli.py` 去掉 loguru 依赖(改 `warnings.warn`)保持
  stdlib-only,`review/coord.py` 改用它,删掉 `review/bd_cli.py`,
  `test_review_module.py` 的零耦合闸新增一条精确 allowlist。
- **收窄(2026-08-18)**:原计划的第三步(删 `quant.review.check_guard` / `.rubric`,
  审计标记零消费者)已回退——用户新判据:静态零 importer 不等于没用,agent 常临场用
  工具取结果不留档,收缩只删 RETIRED/OUTDATED/DUPLICATE,不删能力型工具。两个模块 +
  argparse 子命令(`rubric` / `check-guard`)+ 各自 tests 与 `main` 保持一致地保留。
