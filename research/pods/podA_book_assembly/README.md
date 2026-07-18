# Pod A — Book A assembly (scout fan-out task 11)

**Script:** `eval.py`  
**Family:** `book_a_assembly`  
**Capital:** `starting_balance=500_000`

## Sleeves

| Sleeve | Ledger family | Role |
| --- | --- | --- |
| overnight ETF | `overnight_anom_ts_etf` | alpha candidate (0-cost PASS only) |
| FX value | `fx_value_full` | alpha (marginal PASS @ n_trials=2) |
| risk parity | `risk_parity` | beta sleeve |
| macro overlay on RP | `macro_overlay` | stack=`overlay` vs naked RP Δ |

**Excluded as primary alpha:** `expiry_day_flow`, `crypto_clock_phase` (cost-wall REJECT).

## How to run

```bash
# Hermetic smoke (always available)
uv run python research/pods/podA_book_assembly/eval.py --synthetic

# Baseline US sleeves (point QUANT_DATA_CACHE at a populated cache)
QUANT_DATA_CACHE=/path/to/.baseline_cache \
  uv run python research/pods/podA_book_assembly/eval.py
```

## Latest result (2026-07-18)

See `results.json`.

| Check | Result |
| --- | --- |
| `gate_book` | runnable; synthetic → forced `research_verdict=REJECT`; baseline OHLC audit FAIL on overnight → overnight excluded, full Book A `REJECT` |
| `book_e2e_check` ($500k RP ETF weights) | **ok** (gap ≈ −3 bps) on both synthetic and baseline |
| Overlay vs naked RP | documented in `overlay_vs_naked` |
| Correlation / div_ratio | in `results.json` |

### Honesty notes

1. Baseline CSV **close≠OHL 复权** → overnight open→close sleeve is contaminated; audit fails → sleeve dropped from `gate_book`.
2. FX value sleeve in this fan-out uses a **synthetic** G10-like panel (no Yahoo fetch); not a live `fx_value_full` re-gate.
3. Synthetic path never claims live PASS.
4. RP `book_e2e` at $0.5M is the executable execution smoke for the beta sleeve.
