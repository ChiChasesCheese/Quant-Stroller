"""WorldQuant "101 Formulaic Alphas" (Kakushadze 2016, arXiv:1601.00991) as causal features.

These are **transcriptions of the published formulas** (open source; the paper's formulas are
freely usable) onto our operator vocabulary (:mod:`quant.alpha.operators`), so each alpha runs on
an aligned OHLCV bundle and stays strictly causal (truncation-invariant). Individually these are
weak (IC ~0.01-0.05) and highly collinear by design — the point is to feed the whole set as
features into a causal ML ensemble (breadth), then validate the ENSEMBLE through the gates, not to
trade any single one.

Bundle contract: ``dict`` with ``open/high/low/close/volume`` (and optional ``vwap``) — each a
``(dates x tickers)`` panel, as produced by ``NpzMatrixSource.ohlcv_panels`` or the CN builder.
This is a first, verified batch of the canonical alphas; the remainder fill in over iterations.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from quant.alpha import operators as op

Bundle = dict[str, pd.DataFrame]
AlphaFn = Callable[[Bundle], pd.DataFrame]

_SOURCE = "Kakushadze 2016, arXiv:1601.00991 (formula transcribed; open)"


def _returns(b: Bundle) -> pd.DataFrame:
    return b["close"].pct_change(fill_method=None)


def alpha001(b: Bundle) -> pd.DataFrame:
    r = _returns(b)
    inner = op.stddev(r, 20).where(r < 0, b["close"])
    return op.rank(op.ts_argmax(op.signedpower(inner, 2.0), 5)) - 0.5


def alpha002(b: Bundle) -> pd.DataFrame:
    x = op.rank(op.delta(op.log(b["volume"]), 2))
    y = op.rank((b["close"] - b["open"]) / b["open"])
    return -1 * op.correlation(x, y, 6)


def alpha003(b: Bundle) -> pd.DataFrame:
    return -1 * op.correlation(op.rank(b["open"]), op.rank(b["volume"]), 10)


def alpha004(b: Bundle) -> pd.DataFrame:
    return -1 * op.ts_rank(op.rank(b["low"]), 9)


def alpha006(b: Bundle) -> pd.DataFrame:
    return -1 * op.correlation(b["open"], b["volume"], 10)


def alpha012(b: Bundle) -> pd.DataFrame:
    import numpy as np

    return np.sign(op.delta(b["volume"], 1)) * (-1 * op.delta(b["close"], 1))


def alpha101(b: Bundle) -> pd.DataFrame:
    return (b["close"] - b["open"]) / ((b["high"] - b["low"]) + 0.001)


# registry: name -> (fn, human formula) — tag carries the open-source attribution
ALPHA101: dict[str, tuple[AlphaFn, str]] = {
    "alpha001": (
        alpha001,
        "rank(ts_argmax(signedpower(returns<0?stddev(returns,20):close,2),5))-.5",
    ),
    "alpha002": (alpha002, "-corr(rank(delta(log(volume),2)), rank((close-open)/open), 6)"),
    "alpha003": (alpha003, "-corr(rank(open), rank(volume), 10)"),
    "alpha004": (alpha004, "-ts_rank(rank(low), 9)"),
    "alpha006": (alpha006, "-corr(open, volume, 10)"),
    "alpha012": (alpha012, "sign(delta(volume,1)) * -delta(close,1)"),
    "alpha101": (alpha101, "(close-open)/((high-low)+.001)"),
}


def compute_all(b: Bundle) -> dict[str, pd.DataFrame]:
    """Every registered Alpha101 as a (dates x tickers) feature panel."""
    return {name: fn(b) for name, (fn, _) in ALPHA101.items()}
