# READY — qs-dhj

**STOP:** no push / no PR / no workflows.

| Field | Value |
|---|---|
| ticket | `qs-dhj` |
| branch | `agent/qs-dhj-gecko-solana` |
| local_ready | yes |

## Summary (中文)

GeckoTerminal Solana OHLCV **vendor 评估文档** + hermetic `GeckoTerminalSource` stub（`is_sot=False`，不进默认 ingest）。测试不依赖 live/paid API。

## Verification

```bash
uv run pytest tests/data/test_gecko_src.py -q
uv run ruff check src/quant/data/sources/gecko_src.py tests/data/test_gecko_src.py
uv run mypy src/quant/data/sources/gecko_src.py
```

## Blockers

主池选择偏差 / 生存分析 / fornax raw 归档路径未落地；live 限流未实测。


## Architecture notes (campaign re-review 2026-07-20)

Vendor-eval stub — same as qs-263; RecordedBarsSource template optional later.

**Deepened this round?** no (freeze / honest deliverable).

## Formal deployment review — 2026-07-20

**Base reviewed:** `a910507ba1dbe5b80cf0b7eb03c99970d6c576b5`  
**Remote:** unpublished.  
**Review fix:** enforce the requested `[start, end]` window and reject unsupported timeframes;
previously a zero-overlap response leaked all vendor bars and unknown intervals silently became
daily bars.  
**Fresh verification:** 5 tests passed; ruff, format, and full mypy passed.

**Verdict: READY_LOCAL (evaluation adapter only).** The adapter remains opt-in and
`is_sot=False`; this verdict does not approve a raw archive path, automatic pool selection, or
research use before survivorship/main-pool bias is resolved.
