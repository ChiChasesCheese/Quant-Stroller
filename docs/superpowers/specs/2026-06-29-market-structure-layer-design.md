# Market-structure layer — design

**Date:** 2026-06-29
**Status:** implementing (authorized for autonomous build)

## Problem

Equity markets impose *structural* trading constraints our backtests currently ignore,
so a cross-sectional A-share factor (the lead PEAD work) is backtested as if it could
short, trade through limit-up/down, and resell same-day — none of which a real account can.
The worst offender is China A-shares: **no retail shorting**, **±10% daily price limits**
(can't buy at limit-up / sell at limit-down), and **T+1** (shares bought today can't be sold
until the next day). US has extended-hours nuance but no intraday-resell restriction.

## Design

A small, market-agnostic, **causal** layer that turns a desired weight panel into an
*achievable* one given a market's rules. It plugs into the existing gated pipeline as a
`construct=` hook (`ConstructFn(weights, bundle) -> weights`), so it composes with the
signal and is checked by the truncation-invariance gate for lookahead — no engine changes.

### Config (per-market yaml `trading:` block)

```yaml
trading:
  same_day_resell: false   # A-share T+1: shares bought today can't be sold same day
  allow_short: false       # retail A-shares can't short
  price_limit_pct: 0.10    # ±10% daily limit (None / absent = no limit, e.g. US)
```

US (`us_stock.yaml`) keeps `allow_short: true`, no `price_limit_pct`, `same_day_resell: true`
→ the layer is a no-op, behavior unchanged.

### `quant.market.structure.MarketStructure`

```python
@dataclass(frozen=True)
class MarketStructure:
    allow_short: bool = True
    price_limit_pct: float | None = None
    same_day_resell: bool = True

    @classmethod
    def from_market(cls, market_full: str) -> "MarketStructure": ...   # reads market_config()

    def enforce(self, weights, close) -> weights:        # daily: no-short clip + limit-carry
    def as_construct(self) -> ConstructFn:               # adapter for run_experiment(construct=)
```

- **no-short**: `weights.clip(lower=0)` when `not allow_short`.
- **price-limit carry**: on a day where `|close.pct_change()| >= price_limit_pct` the name
  was limit-up/down and untradeable — you can't change the position, so carry the last
  tradeable weight (`weights.mask(limit_day).ffill()`). Causal (uses today's close vs
  yesterday's, both known at the close you trade on).
- **T+1 (intraday only)**: at daily granularity holding ≥1 bar already satisfies T+1, so
  `enforce` is a no-op for it. A separate `enforce_t_plus_1_intraday(weights, index)` caps
  same-day sells below the day's opening position for intraday panels.

### Integration

Cross-sectional A-share research passes
`construct=MarketStructure.from_market("cn.stock").as_construct()` to `run_experiment`
(composes with any vol-target/turnover construct via function composition). The rules are
then inside the gated pipeline. NautilusEngine-side enforcement (order rejection on limit
days) is a noted follow-up; the vectorized research path is where A-share factors live today.

## Testing (TDD)

- no-short clips negative weights, leaves longs.
- limit-up/down day carries prior weight (no fill); non-limit day trades normally.
- T+1 intraday caps same-day sells.
- `from_market("cn.stock")` reads the yaml rules; `from_market("us.stock")` is a no-op.
- `as_construct()` composes and is truncation-gate clean (no lookahead).
```
