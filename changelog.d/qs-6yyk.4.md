## 2026-08-17 · review 包收敛:单一前门 + 删零消费 rubric/check_guard + bd_cli 去重(qs-6yyk.4,#687)

- **删除**:`quant.review.commands`(click 转发层,5 条 `quant review-*` 命令只是 argv
  拼装再转发给 `python -m quant.review`)——保留 argparse 前门(pure-stdlib 是设计目标,
  `tests/review/test_review_module.py` 硬闸),`.claude/skills` + docs 全部改用
  `python -m quant.review <sub>`。CLI help golden 同步重生成
  (`N_ROOT_ENTRIES` 38→33,`N_HELP_SCREENS` 44→39)。
- **删除**:`quant.review.check_guard` / `quant.review.rubric`(+ 各自的 argparse 子命令
  + tests)——审计确认零消费者(未接入 CI/pre-push/任何 skill,只有 review 自己的测试在
  跑)。`quant.scout.rubric` 是不同模块,未受影响。
- **修复**:`quant.review.bd_cli` 与 `quant.core.bd_cli` 是字节级近重复(仅差一行
  loguru warning)——`core/bd_cli.py` 去掉 loguru 依赖(改 `warnings.warn`)保持
  stdlib-only,`review/coord.py` 改用它,删掉 `review/bd_cli.py`,
  `test_review_module.py` 的零耦合闸新增一条精确 allowlist。
