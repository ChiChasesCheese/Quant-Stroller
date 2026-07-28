<!--
changelog.d/ 是 towncrier 式的碎片目录(qs-t2s2):任何改动 `src/quant/**/*.py` 的 PR
必须在这里新增**一个新文件**(不是编辑 docs/changelog.md 本身),命名
`changelog.d/<ticket-or-#PR>.md`(如 `qs-t2s2.md` 或 `571.md`)——每个 PR 各写各的新
文件,并行 PR 之间结构上不可能冲突,rebase 也不会碰同一行。

以 `_` 开头的文件(如本文件)是保留名,docsgov 的 changelog 硬闸和
`scripts/changelog_compile.py` 都会跳过它们——不会被误判成碎片,也不会被聚合进
docs/changelog.md。

复制这份模板、去掉 `_` 前缀、按下面格式写正文(与 docs/changelog.md 里已有条目同一套
格式,聚合时逐字拼接进去,不做二次改写):

## YYYY-MM-DD · 一句话标题(ticket,#PR)

- **新增/变更/修复**:改了什么、为什么重要、去哪读细节(可链深度页 / ledger /
  `research/backlog`)。至少一条 bullet,且带 PR link(`#NNN`)——docsgov 的
  changelog-malformed 判据两者都要。

聚合时机:碎片**不会**自动进 docs/changelog.md——由发布时手动跑
`scripts/changelog_compile.sh`(或 `uv run python -m scripts.changelog_compile`)聚合,
按条目里的日期倒序插入 docs/changelog.md 的 `---` 之后、第一条既有 `## ` 之前,聚合
完成后**删除**已聚合的碎片文件(避免碎片永远堆着 / 二次聚合重复)。这一步产生一个
docs-only 的 PR,走 `CLAUDE.md` 里「Doc-knowledge rounds」的 rebase-merge 流程,不需要
main env 装任何新依赖、不需要 CI 自动提交。
-->
