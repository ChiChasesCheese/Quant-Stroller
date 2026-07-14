# Forex model audit (xch Perceiver) — replayable harness

Honest audit of xch's forex direction model (`Perceiver`, 3-class 大跌/平盘/大涨)
through **our** quant gates. Self-contained and rerunnable on fornax; every
number in `results/audit_report.json` regenerates from the model + data.

**Bottom line:** the model's headline (Sharpe 2.7 / IC 0.43 / 64% win / +180000%)
is a **non-tradeable synthetic-cross stale-price artifact**. On real tradeable
G10 majors it is a coin flip. High-confidence direct-major signals *do* survive
on independent clean data (~73%) but collapse to **~2 effective bets**
(GBPUSD/NZDUSD, clustered 2021+2026, **zero signals in 2023–2024**) — not
deployable alpha. Full reasoning: [`FINDINGS.md`](FINDINGS.md).

## What lives where (data plane vs git)

Big binaries stay on the fornax data plane (never committed). Git holds code +
small results + provenance.

| Artifact | Location (fornax) | In git? |
| --- | --- | --- |
| Model code + weights (`best_model.pt`) | `~/workspace/xch/fin/forex/` | no (xch's repo) |
| Training samples (`data.npz`, 351M) | `~/workspace/xch/fin/forex/fin_factor/` | no |
| Our clean EODHD FOREX parquets | `~/workspace/zc/data_lake/raw/eodhd/eod/FOREX/` | no |
| quant framework (gates) | `~/workspace/zc/quant/src` | this repo |
| **Audit scripts + verdict JSON** | here | **yes** |
| Data provenance scripts | `provenance/` | **yes** (code only) |

## Provenance chain (how the data was built)

1. `provenance/eodhd_fetch_ohlc.py` — pull EODHD FOREX OHLC → `open/high/low/close.npz`.
2. `provenance/generate_samples.py` — merge → 938-pair panel → 96-day windows +
   10 features + **ATR labels** (`create_atr_labels`, `atr_multiplier=0.35`:
   next-day return vs ±0.35·ATR → 大涨/平盘/大跌 — a causal, legitimate label) +
   temporal train/val/test split → `data.npz`.
3. xch's `main.py` + `models/Perceiver.py` (on fornax) → `best_model.pt`.
4. **This harness** → `results/audit_report.json`.

The split is clean (temporal walk-forward, train∩test timestamps = 0). The
edge is an artifact of the **universe** (≈95% of the 938 pairs are illiquid
synthetic crosses whose stale-quote/bid-ask bounce the model learns to fade)
and **accounting** (pooling N pairs × T days as iid, near-zero cost), not the
split or the label.

## Environments (fornax conda)

| env | python | has | used for |
| --- | --- | --- | --- |
| `cls` | 3.10 | torch, sklearn | inference (`infer.py`) |
| `zc` | 3.12 | quant, pandas, pyarrow | gates/audit (`audit.py`) |

Two envs because `cls` can't import quant (needs py3.11 `typing.Self`) and `zc`
has no torch. `run_all.sh` orchestrates both.

## Rerun (on fornax)

```bash
# deploy: from local, git push fornax main  (checks out under ~/workspace/zc/quant)
cd ~/workspace/zc/quant/research/forex_xch_audit
bash run_all.sh          # ~10s infer + ~1min audit -> results/audit_report.json
```

Individual steps / overrides:

```bash
PYTHONPATH=. CUDA_VISIBLE_DEVICES=7 ~/miniconda3/envs/cls/bin/python infer.py
PYTHONPATH=. ~/miniconda3/envs/zc/bin/python audit.py
# point at a different model / data plane:
QUANT_FOREX_DIR=/path/to/forex QUANT_CLEAN_FX_DIR=/path/to/FOREX bash run_all.sh
```

Expected: `infer.py` prints test argmax acc ≈ 54.5%; `audit.py` writes
`results/audit_report.json` whose `C_direct_majors_per_pair.direct_pooled.hit_pct`
≈ 49.9 (z ≈ −0.1) and `E_highconf_stability_on_clean.per_year` shows the
2021+2026 clustering with 2023/2024 absent.

## Report structure (`results/audit_report.json`)

- `A_their_headline_all_universe` — reproduces their inflated pooled numbers.
- `B_our_framework_all_universe` — honest daily portfolio, net cost, `honesty_report`.
- `C_direct_majors_per_pair` — real majors (coin flip) vs synthetic inverses (artifact).
- `D_confidence_sweep_direct_majors` — their vs **independent clean** hit rate by threshold.
- `E_highconf_stability_on_clean` — per-year / per-pair; exposes the 2-episode clustering.
- `F_capacity` — liquidity ceiling (huge) vs signal scarcity (binding).
- `G_pbo_all_universe` — CSCV probability of backtest overfitting.

## Method reused elsewhere (audit playbook)

Auditing any external "amazing backtest": (1) split tradeable vs untradeable
universe and read the hit rate; (2) daily cross-sectional IC mean/t (never
pooled); (3) per-instrument lag-1 autocorrelation (strong negative = stale
prices); (4) rebuild as one compoundable daily portfolio net real cost through
`quant.experiment.stats.honesty_report`; (5) verify survivors on an
**independent** clean data source.
