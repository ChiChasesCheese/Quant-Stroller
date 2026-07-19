#!/usr/bin/env bash
# Rerun the whole forex-model audit end-to-end on fornax.
#   Step 1 (infer)  runs in env `cls`  (py3.10 + torch, NOT quant).
#   Step 2 (audit)  runs in env `zc`   (py3.12 + quant, NOT torch).
# Paths default to fornax; override with QUANT_FOREX_DIR / QUANT_CLEAN_FX_DIR /
# QUANT_SRC / QUANT_FOREX_CKPT / QUANT_FOREX_AUDIT_OUT (see common.py).
set -euo pipefail
cd "$(dirname "$0")"

CONDA="${CONDA:-$HOME/miniconda3}"
CLS_PY="${CLS_PY:-$CONDA/envs/cls/bin/python}"
ZC_PY="${ZC_PY:-$CONDA/envs/zc/bin/python}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

echo "==> Step 1/2  infer (env cls, torch) — their weights on their test set"
PYTHONPATH=. "$CLS_PY" infer.py

echo "==> Step 2/2  audit (env zc, quant) — honest gates -> results/audit_report.json"
PYTHONPATH=. "$ZC_PY" audit.py

echo "==> DONE. Replayable verdict: results/audit_report.json"
