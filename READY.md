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
