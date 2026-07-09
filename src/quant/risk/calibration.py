"""Predicted-vs-realized risk-model calibration check (lightweight F5 trigger, backlog P7).

:meth:`quant.risk.factor_model.FactorModel.risk` gives an ex-ante ("predicted") per-period
volatility for a book. This module walks forward through history, refitting the
:class:`~quant.risk.factor_model.FactorModel` at each step using **only data available up to
that date** (causal — no peeking at the realized window it is about to be scored against), and
compares that prediction to the volatility the book actually realized over the following
window. The ratio ``realized / predicted`` should hover around 1.0 if the risk model is
well-calibrated; a systematic drift away from 1.0 (e.g. persistently > 1, meaning the model
understates risk) is the signal — per the backlog ticket, also an F5 trigger (a missing/mis-fit
factor is a candidate transient-factor driver).

Deliberately does **not** accept a pre-fit ``FactorModel``: a model fit once over the whole
sample bakes future factor covariance / specific variance into every "prediction," which would
be look-ahead leakage for exactly the check this module exists to run. Instead it re-fits from
scratch (expanding window) at each rebalance step from ``returns``/``exposures`` sliced up to
and including that date only.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.risk.factor_model import FactorModel


def predicted_vs_realized(
    returns: pd.DataFrame,
    exposures: Mapping[str, pd.DataFrame],
    weights: pd.DataFrame,
    *,
    window: int = 21,
    min_train: int = 252,
    method: str = "ols",
) -> pd.DataFrame:
    """Rolling predicted-vs-realized volatility table for a book.

    At each step date ``t`` (walked forward in strides of ``window``, starting once at least
    ``min_train`` periods of history exist): fit a :class:`FactorModel` on
    ``returns``/``exposures`` truncated to ``[:t]`` (causal — ``t`` itself included, nothing
    after), predict the book's ex-ante volatility via ``FactorModel.risk(weights.loc[t])``, then
    compare to the realized volatility of the book's actual (weight-shifted) returns over the
    following ``window`` periods ``(t, t+window]``.

    Args:
        returns: ``(dates x names)`` period returns.
        exposures: ``{factor: (dates x names)}`` exposure panels (same contract as
            :meth:`FactorModel.fit`); already causal by construction is the caller's job, same
            as for ``FactorModel.fit`` itself.
        weights: ``(dates x names)`` book weights; ``weights.loc[t]`` is the position held into
            the forecast window (consistent with the "weight on t-1 earns the return on t"
            convention used elsewhere in ``quant.risk`` — the realized leg here is the book's
            actual shifted return series, not a static hold of ``weights.loc[t]``).
        window: length (periods) of the forward realized-vol window, and the stride between
            successive steps.
        min_train: minimum periods of history required before the first step.
        method: ``FactorModel.fit`` method (``"ols"`` or ``"gls"``).

    Returns:
        A ``DataFrame`` indexed by step date with columns ``predicted_vol``, ``realized_vol``,
        ``ratio`` (``realized_vol / predicted_vol``), and ``n_realized`` (obs used for the
        realized leg). Steps with missing weights or fewer than 2 realized observations are
        skipped. Empty (but correctly columned) if there isn't enough history for even one step.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    if min_train < 1:
        raise ValueError(f"min_train must be >= 1, got {min_train}")

    dates = returns.index
    names = returns.columns
    w_aligned = weights.reindex(index=dates, columns=names)
    held = w_aligned.shift(1)
    book_ret = (held * returns).sum(axis=1, min_count=1)

    cols = ["predicted_vol", "realized_vol", "ratio", "n_realized"]
    n = len(dates)
    rows: list[dict[str, object]] = []

    idx = min_train - 1
    while idx + 1 + window <= n:
        t = dates[idx]
        w_t = w_aligned.loc[t]
        if w_t.isna().all() or not float(w_t.abs().sum()) > 0.0:
            idx += window
            continue

        train_returns = returns.iloc[: idx + 1]
        train_exposures = {f: e.iloc[: idx + 1] for f, e in exposures.items()}
        try:
            fm_t = FactorModel.fit(train_returns, train_exposures, method=method)
        except ValueError:
            idx += window
            continue

        predicted = fm_t.risk(w_t.fillna(0.0), date=t)

        fwd = book_ret.iloc[idx + 1 : idx + 1 + window]
        n_realized = int(fwd.count())
        if n_realized < 2:
            idx += window
            continue
        realized = float(fwd.std(ddof=1))
        ratio = (realized / predicted) if predicted > 0.0 else float("nan")

        rows.append(
            {
                "date": t,
                "predicted_vol": predicted,
                "realized_vol": realized,
                "ratio": ratio,
                "n_realized": n_realized,
            }
        )
        idx += window

    if not rows:
        out = pd.DataFrame(columns=cols)
        out.index.name = dates.name
        return out

    out = pd.DataFrame(rows).set_index("date")
    out.index.name = dates.name
    return out[cols]


def calibration_summary(
    table: pd.DataFrame, *, band: tuple[float, float] = (0.7, 1.3)
) -> dict[str, object]:
    """Summarize a :func:`predicted_vs_realized` table: median ratio + how many periods drift.

    Args:
        table: output of :func:`predicted_vs_realized`.
        band: a ratio inside this closed interval is considered "well-calibrated"; outside it is
            flagged (systematically < band[0] => model overstates risk; > band[1] => understates).

    Returns:
        A dict with ``n_periods``, ``median_ratio``, ``mean_ratio``, ``n_outside_band``,
        ``frac_outside_band`` and the ``band`` used. All-NaN when ``table`` is empty.
    """
    ratio = table["ratio"].dropna() if "ratio" in table.columns else pd.Series(dtype=float)
    n = len(ratio)
    if n == 0:
        return {
            "n_periods": 0,
            "median_ratio": float("nan"),
            "mean_ratio": float("nan"),
            "n_outside_band": 0,
            "frac_outside_band": float("nan"),
            "band": band,
        }
    outside = (ratio < band[0]) | (ratio > band[1])
    return {
        "n_periods": n,
        "median_ratio": float(np.median(ratio)),
        "mean_ratio": float(ratio.mean()),
        "n_outside_band": int(outside.sum()),
        "frac_outside_band": float(outside.mean()),
        "band": band,
    }
