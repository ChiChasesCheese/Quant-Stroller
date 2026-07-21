# qlib_lab — isolated qlib alpha-mining lab

qlib proposes candidate factors at scale; the main framework's gates (purged-CV /
DSR / PBO, cost model, market structure) dispose. Design:
`docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md`.

**Own env** (never mix with the main one — pyqlib drags mlflow/gym/cvxpy/etc.):

```bash
cd qlib_lab
uv sync --extra dev              # own uv.lock; quant installed editable from ..
uv run pytest                    # synthetic-bundle suite, no network
```

**The loop** (dev baseline; real runs use fornax panels):

```bash
uv run qlab stage-baseline --staging .staging/us_dev                     # our bars -> staging CSVs
uv run qlab dump --csv-dir .staging/us_dev --qlib-dir .qlib_data/us_dev  # -> qlib .bin bundle
uv run qlab mine --recipe configs/us_dev25_demo.yaml --qlib-dir .qlib_data/us_dev
uv run qlab list                                                          # survivors in quant.vault

# or all three steps in one command, driven by the recipe's `bundle:` block —
# the remote-automation entry point (one tmux line on fornax = one campaign):
uv run qlab pipeline --recipe configs/cn_hs300zz500_ohlcv.yaml
```

Survivors are persisted via `quant.vault` (`QUANT_ARTIFACTS_DIR`, default
`<repo>/artifacts`) as `factors/<id>/values.parquet + meta.json`; load them back in
the main env with `vault.load_factor_panel(factor_id)` and run the gated funnel
(`run_experiment` → ledger → `promote`).

**Unattended gate loop** (`qs-1yp.22`, distinct from jungle autoloop): after mining,
cron the survivors through `gate_vault_factor` with honest `n_trials` from mine
`n_candidates` meta — never bypasses gates. Hermetic dry-run (no fornax):

```bash
# from repo root (main uv env)
uv run python scripts/qlib_gate_loop.py --synthetic --dry-run \
  --vault-root /tmp/qlib_vault --ledger-root /tmp/qlib_ledger
```

Fornax cron shape: `qlab pipeline` then `scripts/qlib_gate_loop.py --close-from cn
--market cn.stock --long-only` (needs fornax jqdata panel). Recipe stub for the
hermetic path: `configs/synthetic_gate_hermetic.yaml`.

**fornax**: `scripts/fornax_qlib_setup` (one-shot env + persistence roots), then
`scripts/fornax-qlab '<cmd>'` for remote runs (vault at
`~/workspace/zc/quant/artifacts`, GPUs 4-7, `MLFLOW_ALLOW_FILE_STORE=true` preset).

Data contract: staging CSV `date,open,high,low,close,volume,factor` — prices already
adjusted, `factor=1.0`. One exporter (`qlab.data.stage_bars` / `stage_close_panel`),
no ad-hoc conversions.
