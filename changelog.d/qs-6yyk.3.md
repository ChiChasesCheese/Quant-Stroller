## 2026-08-18 · experiment 收缩收窄:只删玩具命令 + 三模块下沉 + 两 Protocol 收回;alpha_league/research_loop/tracking/xref 恢复(qs-6yyk.3,#686)

- **收窄理由(2026-08-18 用户判据)**:静态「0 importer」≠ 没用——agent 会临时 import 工具模块、
  不留代码痕迹;shrink 只准删 RETIRED / OUTDATED / DUPLICATE,能力型模块不删不迁。原提交把
  `alpha_league` / `research_loop`+CLI 组 / `tracking` / `xref` 当零消费者删掉,不满足这条判据——
  四者均已**恢复**(与 `origin/main` 逐字节一致),含各自测试、`experiment/__init__` 再导出、
  `tests/integration/test_public_api.py` pin、`tests/LAYOUT.tsv` 行、相关 docs 段落
  (ADR-0007 去 superseded 标记、CONTEXT.md「research loop」词条、`alpha-league.md`、
  `hf-ai-gap-plan.md`、`experiment-framework.md` 的 tracking 小节、`06-design-patterns.md`
  的 Null Object 落点表)、`family_aliases.registered_alias_pairs`(xref 唯一消费者)。
  探针 `tests/probes/test_qs_6yyk_3.py` 四项全翻阳性对照。
- **连带修复**:`research_loop.py` 的 `gate` 相位原来硬编码走 `quant experiment`(该玩具命令
  这次维持删除),继续指向它会指到幽灵 verb——`DEFAULT_PHASE_CLI["gate"]` 改成空 argv,
  与 propose/promote/patrol 同形,parks at HITL(`quant.experiment.research_loop`;
  `qs-fgat` 因此重开,不再 moot)。
- **本票现在唯一站得住的删除**(真正的 RETIRED/OUTDATED,保留):CLI `quant experiment` /
  `quant book` 玩具命令(硬编码信号写 `cli_momentum` / `cli_book` 家族,`ledger_root=tempfile`,
  不是任何流程的一环)。
- **保留原提交的其余变更**:`events.py` → `research/events.py`、`causal_audit.py` →
  `research/causal_audit.py`、`qlib_gate_loop.py` → `scripts/qlib_gate_loop_lib.py`(跟消费者走);
  `DeskProjection` / `DecayMonitor` 两个单实现 Protocol 收回成具体类。
- CLI help golden 重生:根条目 35→36(research-loop 组回归)、screen 37→42。
