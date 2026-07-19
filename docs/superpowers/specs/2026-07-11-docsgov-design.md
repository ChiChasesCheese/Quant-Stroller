# docsgov — 文档治理机器闸设计

日期:2026-07-11 · 状态:已落地并接入 CI · 模块:`src/quant/docsgov/`

## 背景

用户发现"策略 → ideas 讲解页"等文档纪律没被执行:规则活在 `docs/for-agents.md` 的散文里,
零机器检查——与仓库自己的哲学("闸门是机制,不靠自觉")直接矛盾。调研(docs-as-code CI 闸 /
Giant Swarm frontmatter-validator 的 last_review_date 门禁 / Docvet 式符号级 drift 检测 /
AGENTS.md 标准)后裁定:**确定性脚本优先,AI 只留语义层;所有文档治理 CI 集合成一个
高内聚、零耦合、可独立开发测试的模块**。

## 模块(`quant.docsgov`,4 检查器 + CLI)

| 检查器 | 判什么 | 级别 |
|---|---|---|
| `refs` | docs 行内反引号引用(文件路径 / `quant.` 模块路径含尾段符号 ast 验证 / CLI 子命令)必须存在;fenced block(教学示例)与占位符跳过;历史页豁免;误报进 allowlist | **硬闸** |
| `ideas` | ledger 里每个 family 必须在 `config/docsgov.json` `ideas.pages` 登记:映射到页面(页面存在 + mkdocs nav + ideas/index.md 三件套)或显式 `null`(存量 grandfather,债务可见);新 family 不登记 → 红 | **硬闸** |
| `freshness` | 「现状页」注册表 `{path, last_reviewed, window_days}`:超窗 WARN、超 2 倍窗 FAIL;与 #190 的 git last-updated 互补(updated=动过,reviewed=核对过仍正确) | 硬闸(warn 不红) |
| `narrative` | changelog / research-log 软提醒(自 `scripts/check_docs_sync.py` 吸收,脚本留 shim、CI 契约不变)——叙述性内容无法机械判断,**保持 advisory 是刻意的** | advisory |

**耦合纪律由测试强制**(`tests/docsgov/test_docsgov_module.py`):不 import 任何 `quant.*` 其他模块;
顶层只 stdlib(唯一豁免:`collect_families` 函数体内的惰性 pandas)——`refs`/`freshness`/
`narrative` 可 `PYTHONPATH=src python3 -m quant.docsgov` 零 uv sync 跑;`ideas` 在 quality job
(有 pandas)跑。CLI:`all` / 单检查器 / `touch <页>` / `narrative --base <ref>`。

## AI 层(刻意不进合并闸)

`.claude/commands/docs-audit.md`:三路并行语义审计(数字对账 / 现状页 vs 代码 / 根文档声明)
固化为命令,freshness-warn 是它的天然触发闹钟;审完 `touch` 刷新注册表。2026-07-11 的手动
三路审计(抓到 SPX 数字漂移、run_experiment 签名漂移、alpaca 枚举等)即其原型。

## 首跑战果(闸门自证)

在人工三路审计**刚清扫过**的仓库上首跑仍抓到 6 个真问题:两个 ideas 页链接从未存在的
`research/rejected/*_pit.md`、api.md 引用已删 `quant.app.views`、README 两个"未来文件"写成
真实路径、work-in-flight 快照引用未跟踪 tar。全部修复(而非 allowlist),`all` 清零后接入 CI。

## 后续候选

- ledger 行加 `ideas_page` 列(L5:交付结构化,scoreboard/web 可显示缺页债务);
- refs 扩展:函数签名参数级比对(现只验符号存在);
- ideas grandfather 债务的定期偿还票(67 family 中 63 个 null)。
