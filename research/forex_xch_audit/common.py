# ruff: noqa
"""Shared config + loaders for the forex-model audit harness.

Only imports stdlib + numpy + pandas, so BOTH environments can import it:
  - inference env ``cls`` (py3.10 + torch, NO quant),
  - audit env ``zc``   (py3.12 + quant, NO torch).

All paths default to fornax locations and are env-overridable, so the harness
reruns unchanged wherever the data plane lives.
"""

import os

import numpy as np

# --- paths (fornax defaults; override via env) -----------------------------
FOREX_DIR = os.environ.get("QUANT_FOREX_DIR", "/home/chenheng/workspace/xch/fin/forex")
DATA_NPZ = os.path.join(FOREX_DIR, "fin_factor", "data.npz")
CKPT = os.environ.get("QUANT_FOREX_CKPT", os.path.join(FOREX_DIR, "checkpoints", "best_model.pt"))
# outputs go to OUR workspace (never write into the audited model's dir, which
# stays read-only / pristine). Override via QUANT_FOREX_AUDIT_OUT.
OUT_DIR = os.environ.get(
    "QUANT_FOREX_AUDIT_OUT", os.path.expanduser("~/workspace/zc/forex_audit")
)
PREDS_TEST = os.path.join(OUT_DIR, "preds_test.npz")
QUANT_SRC = os.environ.get("QUANT_SRC", "/home/chenheng/workspace/zc/quant/src")

# --- model config (must match the trained checkpoint) ----------------------
MODEL_CFG = dict(
    hidden_dim=256,
    num_layers=3,
    seq_size=96,
    num_features=10,
    num_heads=16,
    num_classes=3,
    dropout=0.2,
    patch_size=8,
    mlp_ratio=4,
)

# --- universe + cost constants ---------------------------------------------
# direct = real market-convention quotes; inv = their synthetic inverse series
MAJORS_DIRECT = ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDJPY", "USDCHF", "USDCAD"]
MAJORS_INV = ["USDEUR", "USDGBP", "USDAUD", "USDNZD", "JPYUSD", "CHFUSD", "CADUSD"]
MAJORS_ALL = set(MAJORS_DIRECT) | set(MAJORS_INV)
COST_MAJ = 1.5e-4  # round-trip, liquid majors
COST_OTHER = 20.0e-4  # round-trip, illiquid / synthetic crosses
COST_HICONF = 0.5e-4  # generous 0.5bp for the direct-major high-confidence book
HICONF_THRESHOLD = 0.5
PPY = 252  # daily FX bars
RET_CLIP = 0.5  # drop |1-day return| > 50% as data errors


def norm_pairs(arr):
    """Uppercase, strip '/', to a string ndarray."""
    return np.char.replace(np.char.upper(np.asarray(arr).astype(str)), "/", "")


def load_preds(path: str = PREDS_TEST) -> dict:
    """Load a predictions npz produced by infer.py into a plain dict of arrays."""
    d = np.load(path, allow_pickle=True)
    out = {k: d[k] for k in d.files}
    out["pair"] = norm_pairs(out["pair"])
    out["score"] = out["p_up"].astype(float) - out["p_down"].astype(float)
    out["pred"] = np.argmax(np.stack([out["p_down"], out["p_stable"], out["p_up"]], axis=1), axis=1)
    out["r"] = (out["day129"].astype(float) - out["day128"].astype(float)) / out["day128"].astype(
        float
    )
    return out


def clean_returns_by_date(pairs, dates, symbols):
    """Real 1-day return clean[date]/clean[date-1]-1 from OUR independent bars.

    Reads via the sanctioned data-layer API (``default_source_for`` ->
    ``RawSource`` for ``fx.spot``), never a raw file path — so it obeys the repo
    layer discipline. ``dates`` are the per-sample day129 (target) dates.
    Returns an array aligned to ``pairs``; NaN where the pair has no bars.
    Only importable/runnable in the quant env (zc); off-fornax RawSource raises.
    """
    from datetime import UTC, datetime

    import pandas as pd

    from quant.core.symbols import Symbol
    from quant.data.ingest import default_source_for

    start = datetime(2015, 1, 1, tzinfo=UTC)
    end = datetime.now(tz=UTC)
    out = np.full(len(pairs), np.nan)
    for sym in symbols:
        s = Symbol.parse(f"fx.spot.{sym}")
        df = default_source_for(s).fetch_bars(s, start=start, end=end, timeframe="1d")
        if df.empty:
            continue
        close = df.set_index(pd.to_datetime(df["ts"]).dt.tz_localize(None).dt.normalize())["close"]
        close = close[~close.index.duplicated()].sort_index()
        idx, vals = close.index, close.values
        m = pairs == sym
        pos = np.clip(idx.searchsorted(pd.to_datetime(np.asarray(dates)[m])), 1, len(idx) - 1)
        out[np.where(m)[0]] = vals[pos] / vals[pos - 1] - 1.0
    return out
