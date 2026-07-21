# READY — qs-dzl

**local ready, awaiting human push**

| Field | Value |
| --- | --- |
| Ticket | `qs-dzl` |
| Branch | `agent/qs-dzl-orphan-registry` |
| Worktree | `/Users/chizhang/Code/quant/.claude/worktrees/qs-dzl` |
| Commit | `fix(data): single-track registry via ingest (qs-dzl)` |
| Ticket status | left **open** (not closed) |

## Summary

`quant.data.registry` 不是零调用者：已由 `ingest.register_default_sources` /
`default_source_for` 接线（yaml `data.source` → `_SOURCE_BUILDERS` → registry）。
真正的并行分派是 `OpenBBSource` import-time `register(...)`（无任何
`source_for(..., "openbb")` 调用方）。已删除该旁路，并加契约测试锁定单轨；
同步清掉仍写「孤儿」的文档行。

## Files changed

- `src/quant/data/openbb/source.py` — 删除 import-time `register`
- `src/quant/data/registry.py` — 模块 docstring：backing lookup，非第二公开 API
- `src/quant/data/ingest.py` — 注明 bars 模式唯一生产写入方
- `tests/data/test_registry.py` — 单轨 + AST「仅 ingest 可注册」测试
- `docs/architecture/freqtrade-full-comparison.md` — 地图表过时「孤儿」行
- `docs/architecture/seams.md` — 禁止适配器自注册
- `docs/reference/capabilities.md` — registry/ingest 能力描述对齐单轨

## Verification (exact)

```bash
uv sync --extra dev --extra app --extra web --extra docs
uv run pytest tests/data/test_registry.py tests/data/test_ingest.py tests/data/test_openbb_source.py -q
# → 20 passed

uv run ruff check src/quant/data/registry.py src/quant/data/ingest.py \
  src/quant/data/openbb/source.py tests/data/test_registry.py
# → clean

uv run ruff format --check src/quant/data/registry.py src/quant/data/ingest.py \
  src/quant/data/openbb/source.py tests/data/test_registry.py
# → already formatted

uv run mypy src/quant/data/registry.py src/quant/data/ingest.py \
  src/quant/data/openbb/source.py
# → No issues found

# pre-commit (on commit): ruff + mypy src + mkdocs build --strict → green
```

## Acceptance checklist

- [x] Grep callers: registry 非孤儿；生产写入仅 `ingest`
- [x] 无第二套分派：删除 OpenBB 自注册旁路
- [x] 唯一接线：yaml → `_SOURCE_BUILDERS` → registry → `default_source_for`
- [x] 测试：单轨类型对齐 + AST 禁止旁路注册
- [x] 文档：删清/更正「孤儿」宣称
- [x] scoped pytest / ruff / mypy 绿
- [x] 本地 commit；**未** push / **未** `gh pr create`
- [x] 票保持 open；bd note 指向本 READY

## Known gaps

- `docs/architecture/advanced.md` 候选 4 正文仍保留历史「是孤儿」措辞（页眉已标 ✅ 落地）；未改叙事档案。
- OpenBB 未加入 `_SOURCE_BUILDERS`：仍为显式构造的 opt-in adapter（符合「非默认源」），仅去掉死注册。
- 未跑全量 `pytest`（scoped only）。


## Architecture notes (campaign re-review 2026-07-20)

**Architecture confirmed (B1):** registry single-track via ingest — OpenBB self-register deleted. qs-oie rebased in this campaign to drop its remaining import-time register. Keep AST contract test as the seam lock.

**Verification re-run:** `uv run pytest tests/data/test_registry.py -q` (prior)

## Formal deployment review — 2026-07-20

**Base reviewed:** `a910507ba1dbe5b80cf0b7eb03c99970d6c576b5`  
**Remote:** unpublished.  
**Fresh verification:** 20 tests passed; ruff, format, and full mypy passed.

**Verdict: READY_LOCAL.** The change removes OpenBB import-time self-registration and locks the
single yaml → `_SOURCE_BUILDERS` → registry route without making OpenBB a default bars source.
No parallel dispatch interface or raw/bars/panel violation remains in the reviewed diff.
