## 2026-08-18 · ledger 加 source_script 列,script↔判决关联不再只靠字面量反查(qs-6yyk.25,#0)

- **新增**:`run_experiment` 现在把调用方脚本自动写进 ledger 行的 `source_script`
  (`__main__.__file__`/`sys.argv[0]` 相对仓根解析,解不出或不在仓内时为 `None`)。此前
  ledger 68 列里没有任何一列记录「这行是哪个脚本产出的」——反查只能靠 `exp_id`/`family`
  字面量在 `research/**/*.py` 里 grep,一次清杂审计的 33 个脚本仅靠这条脆弱链路才保住
  attribution。段 B `finish_experiment` 新增可选形参 `source_script=`(schema-tolerant,
  老行读 `NULL`);只有 `run_experiment` 自动填,直接调用 `finish_experiment` 的批跑路径
  (`alpha_queue.run_queue`)默认 `None`,除非显式传入。
- **回填**:一次性脚本 `scripts/backfill_ledger_source_script.py` —— AST 解析
  `research/**/*.py`,把每行的 `family`(优先)/`exp_id` 与脚本实际写出的字面量匹配,唯一
  命中才填,同一字面量出现在 >1 个脚本(如 `cn_ew_bench` 这类跨 pod 共享的基准 family)标
  ambiguous 留空。**只跑在 in-repo 镜像上**(`research/ledger_snapshot.parquet`):449 行
  存量里 251 填上、36 歧义、162 未匹配。canonical ledger(`~/.quant/ledger`,worktree 外)
  未动——脚本 docstring 里留了给 operator 的一行回填命令。
- **审计(part B,facts only)**:`tests/experiment/test_pod_verdicts_reach_the_ledger.py`
  新增基于 `eval.py` 源码字面量提取的判据(区别于既有的 `pod_verdicts_without_ledger`
  JSON-payload 判据),对 committed mirror 断言;当前无法追溯到 mirror 的 family 字面量用
  `pytest.mark.xfail(strict=True)` 记录,列表见 PR body。
- **探针**:`tests/probes/test_qs_6yyk_25.py`(ADR-0012),同 PR 内先红后绿,无 xfail
  (task 票收尾探针,往后当永久回归守卫)。
