---
description: LLM 语义对账:三路并行审计 docs 与代码/数据现状的偏差,产出修订并刷新 freshness 注册表(docsgov 的 AI 层,机器闸抓不到的语义漂移归它)
---

对本仓库做一轮**文档语义对账**。确定性检查(引用存在性/ideas 覆盖/review 时限)已由
`uv run python -m quant.docsgov all` 在 CI 强制——本命令只负责机器闸抓不到的**语义层**:
数字与来源不符、把已退役能力写成现状、签名/参数漂移、明显废话。

## 步骤

1. **先跑机器闸**:`uv run python -m quant.docsgov all` ——若有 FAIL 先修完再继续。
2. **确立"现状事实清单"**:读 `docs/changelog.md` 最近 2 周条目 + `git log origin/main --oneline -20`,
   列出本轮审计要对照的当前事实(引擎清单、已删模块、新能力、数据基线状态)。
3. **三路并行 fan-out**(Explore agents,very thorough,不改文件只报告;prompt 里带上第 2 步的事实清单):
   - A 路:`docs/concepts/` + `docs/deep/` —— 重点:实测数字是否与 `research/` 来源文件一致
     (数字漂移=幻觉高发区)、被后续研究推翻的结论;
   - B 路:其余 docs 目录 + `mkdocs.yml` nav 一致性 —— 重点:现状清单页
     (capabilities/module-graph/for-agents)与代码不符、API 签名漂移(对照 `src/quant` 源码);
   - C 路:`CLAUDE.md` / `README.md` / `CONTEXT.md` / `research/**/*.md` 的头部现状声明 ——
     重点:仍标 TODO 但已做、引用已删文件、失效前提。
4. **汇总执行**:按"过时改写 / 数字对齐来源 / 废话删除"处置;历史页(diary/adr/changelog
   旧条目)只标注不改写。修订后 `uv run --extra docs mkdocs build --strict` 必须绿。
5. **刷新 review 戳**:对本轮核对过的每个注册页
   `uv run python -m quant.docsgov touch <docs/页.md>`;若发现值得纳管的新现状页,加进
   `config/docsgov.json` 的 `freshness.pages`。
6. **收尾**:`docsgov all` 复跑清零 → 按 doc-knowledge 流程提交(只动 docs/backlog,
   commit message 注明本轮审计范围与 findings 计数)。

## 节奏

freshness 闸的窗口(45–90 天)就是本命令的天然闹钟:CI 出现 freshness-warn 即应跑一轮。
无 warn 时不需要主动跑——机器闸兜底日常,本命令只在语义漂移积累后做深清。
