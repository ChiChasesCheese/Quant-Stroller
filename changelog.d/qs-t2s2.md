## 2026-07-28 · changelog 改成 towncrier 式碎片目录(qs-t2s2,#PR_PLACEHOLDER)

- **变更**:`docs/changelog.md` 不再是编辑现场——任何改 `src/quant/**/*.py` 的 PR 现在
  在 `changelog.d/<ticket-or-#PR>.md` 新增一个碎片文件(模板 `changelog.d/_template.md`),
  `quant.docsgov.changelog` 硬闸判据从"改了 docs/changelog.md"改成"新增了非模板碎片
  (`is_changelog_fragment`)+ 碎片新增行带 bullet + PR link"(`check_changelog`/
  `added_fragment_lines`,强度不降)。根因:单文件顶部插入是并行开发的结构性串行点
  ——2026-07-27 通宵清票实测 11 个并行 PR、7 次 rebase 往返,CI 成本 O(N²)。
- **新增**:`scripts/changelog_compile.py`(+ `scripts/changelog_compile.sh` 手动入口)
  —— 纯 stdlib 聚合脚本,把 `changelog.d/*.md` 按条目日期倒序拼进 `docs/changelog.md`
  的既有条目之前,聚合完删除已聚合的碎片。评估过直接用 towncrier:`docsgov` 包被
  `tests/docsgov/test_docsgov_module.py` 强制 stdlib-only + 零 `uv sync`,towncrier
  作为第三方包无论 import 还是 subprocess 调用都要求先装进某个 env,直接违反这条
  "零依赖硬闸"的架构不变量(同类问题另一实例:griffe/prefect 撞版本的污染票),故未采用。
- **修复**:`docs/changelog.md` 维护约定段落 / `CLAUDE.md` Doc-knowledge rounds 一并
  更新,指向新的碎片流程。
