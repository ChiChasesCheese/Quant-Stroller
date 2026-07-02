"""Systematic price-volume feature set (qlib Alpha158-style templates x windows) — the breadth engine.

Reuses the **design** of Microsoft qlib's Alpha158 (github.com/microsoft/qlib, MIT): instead of
hand-transcribing hundreds of bespoke formulas, generate many features from a few economically
grounded templates evaluated across a window grid — K-line shape (single-bar) + rolling
price/volume statistics. ~50 features from ~10 templates x 5 windows, all strictly causal
(rolling over the past only) and close-normalized (scale-free, cross-sectionally comparable), so
the whole set feeds a causal ML ensemble for breadth (IR = IC x sqrt(Breadth)).

Bundle contract: ``dict`` with ``open/high/low/close/volume`` panels (``NpzMatrixSource.ohlcv_panels``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha import operators as op

Bundle = dict[str, pd.DataFrame]
_EPS = 1e-12
WINDOWS = (5, 10, 20, 30, 60)


def _kline(b: Bundle) -> dict[str, pd.DataFrame]:
    """Single-bar candle-shape features (causal — current bar only), normalized by open / range."""
    o, h, low, c = b["open"], b["high"], b["low"], b["close"]
    rng = (h - low) + _EPS
    hi_oc = np.maximum(o, c)
    lo_oc = np.minimum(o, c)
    return {
        "KMID": (c - o) / (o + _EPS),
        "KLEN": (h - low) / (o + _EPS),
        "KMID2": (c - o) / rng,
        "KUP": (h - hi_oc) / (o + _EPS),
        "KUP2": (h - hi_oc) / rng,
        "KLOW": (lo_oc - low) / (o + _EPS),
        "KLOW2": (lo_oc - low) / rng,
        "KSFT": (2 * c - h - low) / (o + _EPS),
        "KSFT2": (2 * c - h - low) / rng,
    }


def _rolling(b: Bundle, w: int) -> dict[str, pd.DataFrame]:
    """Rolling price/volume templates at horizon ``w`` (all causal, close-normalized)."""
    c, h, low, v = b["close"], b["high"], b["low"], b["volume"]
    logv = op.log(v + 1.0)
    up = (c > op.delay(c, 1)).astype(float)
    lo_w, hi_w = op.ts_min(low, w), op.ts_max(h, w)
    return {
        f"ROC{w}": op.delay(c, w) / (c + _EPS),
        f"MA{w}": op.ts_mean(c, w) / (c + _EPS),
        f"STD{w}": op.stddev(c, w) / (c + _EPS),
        f"MAX{w}": hi_w / (c + _EPS),
        f"MIN{w}": lo_w / (c + _EPS),
        f"RSV{w}": (c - lo_w) / ((hi_w - lo_w) + _EPS),
        f"BETA{w}": op.delta(c, w) / (w * c + _EPS),  # slope proxy
        f"RANK{w}": op.ts_rank(c, w),
        f"CORR{w}": op.correlation(c, logv, w),
        f"CNTP{w}": up.rolling(w).mean(),  # fraction of up days
        f"VMA{w}": op.ts_mean(v, w) / (v + _EPS),
    }


def systematic_features(b: Bundle, windows: tuple[int, ...] = WINDOWS) -> dict[str, pd.DataFrame]:
    """All Alpha158-style features as ``name -> (dates x tickers)`` causal panels."""
    out: dict[str, pd.DataFrame] = dict(_kline(b))
    for w in windows:
        out.update(_rolling(b, w))
    return out
