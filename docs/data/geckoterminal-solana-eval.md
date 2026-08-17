# GeckoTerminal × Solana meme-coin OHLCV — vendor evaluation (qs-dhj)

_Status: evaluation + hermetic stub. Not warehouse SoT. Live paid API not required for CI._

## Scope

Assess GeckoTerminal public API as a **chain DEX OHLCV** axis for Solana pools
(meme-coin / capacity_niche research), per `DATA_SOURCES_REPORT` checklist.

## Kill / caution criteria

| Check | Finding | Gate |
|---|---|---|
| Free API rate limit | Public `api.geckoterminal.com` is rate-limited; bursts fail without key | Soft — cache + backoff |
| Pool selection bias | Many tokens have multiple pools; “main pool” heuristics skew volume | **Hard for research honesty** — must pin `pool_address` |
| Survivorship | Dead pools vanish; no free survivorship-free universe | Hard for long history |
| Paid tier | Not required for stub/eval; do not block CI on paid key | Soft |

## Seam shipped (later retired)

- A `GeckoTerminalSource` `DataSource` stub (`is_sot=False`, injectable `httpx.Client`,
  **never** registered in `ingest._SOURCE_BUILDERS`) shipped with this eval and was
  **removed in qs-6yyk.1** (codebase shrink 2026-08) as a zero-consumer module. The eval
  conclusions above stand on their own; the stub lives in git history if the line is revived.

## Blockers (honest)

1. No fornax raw archive path yet for Solana DEX pools.
2. Universe construction (which pools / which tokens) is undefined — out of scope.
3. Live free-tier smoke not run in this ticket (network/quota).

## Next

If research needs the axis: archive raw OHLCV under `raw/geckoterminal/` + adapter tests
mirroring CCXT; keep opt-in (never silent default).
