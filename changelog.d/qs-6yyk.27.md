## 2026-08-18 · Module map: "0 static importers" no longer means "dead code" (qs-6yyk.27, #701)

- **New**: `quant.docsgov.module_map` scans `src/quant/**/*.py` (480 modules) with the AST and
  generates `docs/architecture/module-map.md` grouped by package: LOC / one-line role / role tag /
  importer counts from four sources (`src`, `tests`, `research`, `scripts`) / entry points (CLI
  `COMMAND_MODULES`, FastAPI routers, `python -m` in githook / CI workflows). See the
  `classify_role` docstring for role priority; the key one is `tool`: no cross-package src importer,
  but a dedicated test file or a real module-level docstring, labelled "callable on the spot" and
  not deleted as dead code.
- **New**: `uv run python -m quant.docsgov module-map` (checks that the committed page matches the
  current AST) / `--write` (regenerate and write back), wired into `docsgov all` (pre-push / CI hard
  gate).
- **Background**: the 2026-08 shrink campaign (epic `qs-6yyk`) used "0 static importers" as the
  deletion criterion and deleted the wrong modules: agents often `import` a tool module on the spot,
  run it once to get a result, and leave no import record, which the AST graph cannot see but which
  does not mean nobody uses it. This gate plus this page are the added mechanism: check the role
  before deleting or moving a module, and never treat `tool`/`kernel`/`entry` as shrink candidates
  just because "nobody imports it".
- `docs/for-agents.md` / `CLAUDE.md` / `docs/architecture/index.md` gain pointers;
  `tests/architecture/test_module_map_fresh.py` + `tests/docsgov/test_module_map.py` cover it.
