# Macro data layer + indicators + position overlay — design

_2026-06-28. Status: approved, in implementation._

## Goal

Bring **macro-level inputs** into the framework to guide position sizing and
bull/bear-regime management. Today every regime signal in the repo is
price-MA-driven (`strategy/regime.py`, `backtest/regime.py`); no macro *data*
feeds the position decision. This adds:

1. A mature **macro data layer** (acquisition → storage → cache-first load),
   source-agnostic, mirroring the `data/fundamentals/` family.
2. **Macro indicators** (pure functions): yield-curve term spread, variance
   risk premium (VRP), credit-stress proxy, composite risk-on/off state.
3. A **position overlay** that turns macro state into a weight scaler / regime
   gate, composing with the existing `run_experiment` `construct=` hook and
   `strategy/regime.apply_vol_target`.
4. **Research deliverables** proving the indicators carry a *cross-market,
   strong-confidence* regularity (anchored on US equity, cross-validated on
   FX/crypto), plus two strategy studies (VRP timing, macro overlay) run
   honestly through the gates.

The macro indicators are designed to be reused later as an **indicator source**
feeding higher-complexity strategy signals/factors.

## EODHD access (measured 2026-06-28, key `69defbd…`)

The provided key is a **paid monthly** account (100k req/day), not free tier.

| Endpoint | Status | Use |
|---|---|---|
| EOD `US3M/2Y/5Y/10Y/30Y.GBOND` | ✅ live | full yield curve (term spread / inversion = recession lead) |
| EOD `VIX.INDX` | ✅ live | fear gauge / implied-vol leg of VRP |
| EOD `DXY.INDX`, `HYG.US`, `LQD.US` | ✅ live | dollar trend / credit-stress proxy |
| `sentiments` | ✅ live | news sentiment (deferred — not in scope) |
| `macro-indicator` (GDP, unemployment) | ❌ Forbidden | **future** — paved with a clear-error stub |
| `economic-events` (calendar) | ❌ Forbidden | **future** — paved with a clear-error stub |

Most priced series are also free on Yahoo (`^VIX`, `^TNX`, `^IRX`, `DX-Y.NYB`),
so the layer is source-agnostic: **EODHD live + Yahoo fallback**, GDP/calendar
stubbed today and flippable later.

## Architecture (4 layers, aligned with existing conventions)

```
data/macro/                          (new typed family, mirrors data/fundamentals/)
  base.py        MacroSource ABC; fetch(series_ids, start, end) -> [series_id, date, value]
  catalog.py     MacroSeries dataclass + SERIES catalog (canonical id -> per-source symbol, kind, scale)
  sources/
    eodhd_src.py            EODHDMacroSource  (EOD endpoint, live)
    yahoo_src.py            YahooMacroSource  (Yahoo v8 chart, free)
    composite.py            CompositeMacroSource(primary, fallback)
    eodhd_indicator_src.py  EODHDIndicatorSource — STUB, raises MacroAccessError naming endpoint
  store.py       MacroStore (CSV under market_data/macro/<id>.csv, git-friendly)
  ingest.py      load_macro(series, start, end, source=, store=) cache-first; default_macro_source()

quant/macro/                         (new domain package: signal + regime)
  indicators.py  term_spread, realized_variance, variance_risk_premium,
                 credit_spread_proxy, macro_risk_state  (pure, strictly causal)
  overlay.py     MacroRegimeOverlay — risk state -> weight scaler / gate; construct-hook compatible

research/
  macro_consistency_e2e.py       cross-market regularity check (US anchor, FX/crypto cross-val)
  vrp_timing_e2e.py              VRP timing (clears BACKLOG C2)
  macro_regime_overlay_e2e.py    overlay applied to SPY / momentum book, gated + regime breakdown
```

### Layer 1 — data acquisition

- `MacroSource.fetch(series_ids, start, end) -> DataFrame[series_id, date, value]`
  (long format, `MACRO_COLS = ["series_id", "date", "value"]`), mirroring
  `FundamentalSource.fetch`.
- `catalog.py`: `MacroSeries(id, kind, eodhd, yahoo, yahoo_scale, description)`
  where `kind ∈ {rate, index, price}`. `yahoo_scale` normalizes vendor quirks
  (e.g. `^TNX`/`^IRX` quote yield ×10; EODHD GBOND is the plain yield).
  Initial catalog: `UST3M, UST2Y, UST5Y, UST10Y, UST30Y, VIX, DXY, HYG, LQD`.
- `EODHDMacroSource` reads the key from `settings().eodhd_api_key` — **never
  hard-coded, never committed**. On `Forbidden`/empty it returns empty so the
  composite can fall back.
- `YahooMacroSource` reuses the Yahoo v8 chart transport (no key).
- `CompositeMacroSource(primary, fallback)` tries primary; on empty/error per
  series, fills from fallback.
- `EODHDIndicatorSource` (paved stub): `gdp()/unemployment()/economic_events()`
  hit the real endpoints but raise `MacroAccessError("<endpoint> requires an
  EODHD plan upgrade; available today: EOD GBOND/INDX/US + sentiments")` while
  Forbidden. A test asserts the error today; flipping it on later removes one skip.
- `MacroStore`: CSV `market_data/macro/<id>.csv` with `[date, value]`, append +
  dedup, `coverage`/`read`/`write`/`fetched_envelope`/`record_fetch`.
- `load_macro(...)`: cache-first head/tail gap fetch, mirroring `load_bars`.

### Layer 2 — indicators (pure functions, strictly causal)

- `term_spread(long_y, short_y)` → `long − short` (UST10Y−UST3M); inversion (<0)
  is the recession lead.
- `realized_variance(returns, window=21, periods_per_year=252)` → trailing,
  annualized.
- `variance_risk_premium(vix, realized_var)` → `(vix/100)² − realized_var`.
- `credit_spread_proxy(hyg, lqd)` → log(LQD/HYG) trend as HY-stress proxy.
  **Labeled a proxy** — true OAS needs the future macro API (same discipline as
  the FX-carry "realized proxy" note).
- `macro_risk_state(...)` → composite of {curve inversion, VIX regime, credit
  trend} into a risk-on (1) / risk-off (0) series, every input `shift(1)`-ed.

### Layer 3 — position overlay

- `MacroRegimeOverlay`: `apply(weights, bundle) -> weights`. Risk-off scales the
  book toward cash by a configurable floor; reuses `apply_vol_target`. Signature
  matches `ConstructFn = (weights, bundle) -> weights` so it drops into
  `run_experiment(construct=...)` and is causality-gated for free by the
  truncation gate.

### Layer 4 — research deliverables

1. **Cross-market consistency** (`macro_consistency_e2e.py`): the headline
   "mature architecture, data → indicator, consistent regularity". For each
   macro state (e.g. VIX-high, curve-inverted, VRP-positive) measure the
   *sign-consistent* effect on forward returns / forward realized vol across
   markets — **US equity (SPY) as the anchor, FX and crypto (BTC) as
   cross-validation** (per the project rule: traditional markets anchor, crypto
   only confirms). Report effect size + a simple confidence check (t-stat /
   sign agreement across markets). A regularity counts only if it holds with the
   *same sign* on the anchor and at least one cross-market.
2. **VRP timing** (`vrp_timing_e2e.py`): long SPY when trailing VRP is positive,
   strict forward returns, through `run_experiment` (DSR/truncation/PBO) +
   `regime_breakdown` (2008/2020/2022). Clears BACKLOG **C2**.
3. **Macro overlay strategy** (`macro_regime_overlay_e2e.py`): apply the overlay
   to SPY buy-hold and a momentum book; full-sample + regime breakdown vs
   buy-hold; honest verdict.

All studies emit honest ledger/scoreboard rows and a BACKLOG writeback —
**positive or negative**.

## Testing (TDD; network never hit in tests — repo convention)

`tests/test_macro_*`: sources (mocked JSON in the captured shape), catalog
integrity + scale, store round-trip + cache-first gaps, indicator math +
causality (no lookahead), overlay de-risking + causality, indicator-stub error.
`mypy --strict` 0, `ruff` 0, existing ~300 tests stay green.

## YAGNI / scope

In: yield curve, VIX, VRP, credit proxy, dollar; EODHD live + Yahoo fallback;
one consistency study + two strategy studies. Out (future): economic-calendar
trading, sentiment factor, true credit OAS (needs macro API), intraday macro.

## Config & ops

- `Settings.eodhd_api_key` from `.env` (gitignored; key not committed).
- `scripts/seed_macro_data.py` commits the baseline CSVs under `market_data/macro/`.
- `quant macro ingest -s UST10Y --start 2004-01-01` CLI subcommand.
