## 2026-08-19 · experiment 收缩再收窄:只剩三模块下沉 + 两 Protocol 收回(qs-6yyk.3,#686)

- **收窄理由(2026-08-18/19 用户判据,两轮)**:静态「0 importer」≠ 没用——agent 会临时 import
  工具模块、不留代码痕迹;shrink 只准删 RETIRED / OUTDATED / DUPLICATE,能力型模块不删不迁。
  原提交把 `alpha_league` / `research_loop`+CLI 组 / `tracking` / `xref` 当零消费者删掉,
  第一轮已恢复四者。第二轮进一步发现:CLI `quant experiment` / `quant book` 也不是灰区
  demo——`research_loop` 的 `gate` 相位就硬编码接在 `quant experiment` 上
  (`DEFAULT_PHASE_CLI["gate"]`),两条命令是 research-loop 的**真实消费者**,删了它们等于
  砍断 research_loop 唯一能自动前进(非 HITL)的相位。**两条命令也恢复**,`DEFAULT_PHASE_CLI`
  与 ADR-0007 相应备注一并复原到 `origin/main` 原样。
- 全部恢复项均与 `origin/main` **逐字节一致**:`alpha_league.py` / `research_loop.py`
  (含 `ClickPhaseRunner`)/ `tracking.py` / `xref.py` / `commands.py` 的
  `experiment`/`book`/`research-loop` 三条命令组,各自测试(含
  `tests/cli/test_cli.py` 的 3 条 e2e/synthetic 用例、`tests/experiment/test_tracking_sink.py`)、
  `experiment/__init__` 再导出、`tests/integration/test_public_api.py` pin、
  `tests/LAYOUT.tsv` 行、相关 docs 段落(ADR-0007、`CONTEXT.md`、`alpha-league.md`、
  `hf-ai-gap-plan.md`、`experiment-framework.md` tracking 小节、`06-design-patterns.md`
  Null Object 表、`for-agents.md`、`getting-started.md`、`citadel-framework-prd.md`、
  `capabilities.md`)、`family_aliases.registered_alias_pairs`。
  探针 `tests/probes/test_qs_6yyk_3.py` 四模块 + 三命令全翻阳性对照。
- **本票现在唯一站得住的变更**(真正符合 RETIRED/OUTDATED/DUPLICATE 或纯移动语义,均保留):
  - `events.py` → `research/events.py`、`causal_audit.py` → `research/causal_audit.py`、
    `qlib_gate_loop.py` → `scripts/qlib_gate_loop_lib.py`(跟唯一消费者走,不是删除)。
  - `DeskProjection` / `DecayMonitor` 两个单实现 Protocol 收回成具体类
    (`FileDeskProjection` / `DefaultDecayMonitor`)。
- CLI help golden 恢复到 `origin/main` 原样:根条目 38、screen 44(与第一轮收窄的中间态
  36/42 相比,`experiment`/`book` 回归后再涨 2/2,数值与 main 完全重合)。
