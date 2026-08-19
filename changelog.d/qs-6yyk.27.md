## 2026-08-18 · 模块地图:让「0 静态 importer」不再等于「死代码」(qs-6yyk.27, #PR_NUMBER)

- **新增**:`quant.docsgov.module_map` —— AST 扫描 `src/quant/**/*.py`(480 个模块),按包分组生成
  `docs/architecture/module-map.md`:LOC / 职责一句话 / role 标签 / `src·tests·research·scripts`
  四路 importer 计数 / 入口(CLI `COMMAND_MODULES` / FastAPI router / githook·CI workflow 的
  `python -m`)。role 优先级见 `classify_role` docstring;核心是 `tool` —— 0 个跨包 src importer,
  但有专属测试文件或真实模块级 docstring,标注「可临场调用」,不当死代码删。
- **新增**:`uv run python -m quant.docsgov module-map`(检查提交页是否与 AST 现状一致)/
  `--write`(重新生成并写回),已挂进 `docsgov all`(pre-push / CI 硬闸)。
- **背景**:2026-08 收缩战役(epic `qs-6yyk`)曾把「0 静态 importer」当删除判据删错模块——agent
  常常临场 `import` 一个工具模块跑一次拿结果,从不留下 import 记录,AST 图看不到但不代表没人用。
  这条闸 + 这页地图是补的机制:删/迁模块前先查 role,`tool`/`kernel`/`entry` 一律不因「没人
  import」当收缩候选。
- `docs/for-agents.md` / `CLAUDE.md` / `docs/architecture/index.md` 补指针;
  `tests/architecture/test_module_map_fresh.py` + `tests/docsgov/test_module_map.py` 覆盖。
