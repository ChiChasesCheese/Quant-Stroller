"""Capacity / turnover / decay metrics for the promotion funnel (Citadel-PRD F4).

The gates prove an edge is statistically real; these answer the questions a capital allocator
also asks before funding it:

* **turnover** — how much do we churn (efficiency scales hyperbolically as this falls)?
* **capacity** — how many dollars can this carry before its own market impact eats the edge
  ("$0.8 @ $5B beats $1.5 @ $100M")?
* **decay** — is the edge fading out-of-sample (the alpha-zoo "decay test is the last gate")?

A high-Sharpe but tiny-capacity, fast-decaying signal must not outrank a durable, scalable one.
:func:`decay_gate` returns a :class:`~quant.experiment.gates.GateResult` so it slots next to
DSR/PBO in the funnel (advisory by default; ``blocking=True`` makes a faded edge a FAIL).
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import GateResult


def annual_turnover(weights: pd.DataFrame, *, periods_per_year: int = 252) -> float:
    """Annualized one-way turnover: mean per-period ``0.5·Σ|Δw|`` times ``periods_per_year``.

    A constant book is 0; a book that fully rotates every period is ~1.0 one-way per period.
    """
    # min_count=1 keeps the first (all-NaN diff) row NaN instead of a spurious 0-turnover
    # period that would dilute the mean.
    dw = weights.diff().abs().sum(axis=1, min_count=1)
    one_way = 0.5 * dw
    return float(one_way.mean(skipna=True) * periods_per_year)


def capacity_usd(weights: pd.DataFrame, adv: pd.DataFrame, *, participation: float = 0.10) -> float:
    """Largest NAV (in $) such that every name's per-period traded dollar ``NAV·|Δw|`` stays
    within ``participation`` of that name's average dollar volume (``adv``).

    ``capacity = participation · min_{t,i, |Δw|>0} adv / |Δw|`` — bound by the thinnest name we
    must trade. Returns ``inf`` if the book never trades.
    """
    dw = weights.diff().abs()
    adv_a = adv.reindex(index=weights.index, columns=weights.columns)
    ratio = adv_a.where(dw > 0) / dw.where(dw > 0)
    arr = ratio.to_numpy()
    if not np.isfinite(arr).any():
        return float("inf")
    return float(participation * np.nanmin(arr))


def _sharpe(returns: pd.Series, periods_per_year: int) -> float:
    sd = returns.std()
    if not sd > 0:
        return 0.0
    return float(returns.mean() / sd * np.sqrt(periods_per_year))


def rolling_sharpe(
    returns: pd.Series, *, window: int = 252, periods_per_year: int = 252
) -> pd.Series:
    """Trailing-``window`` annualized Sharpe series."""
    mean = returns.rolling(window).mean()
    sd = returns.rolling(window).std()
    return (mean / sd * np.sqrt(periods_per_year)).where(sd > 0)


def sharpe_decay(
    returns: pd.Series, *, periods_per_year: int = 252, min_ratio: float = 0.5
) -> dict[str, object]:
    """First-half vs second-half Sharpe, the decay ratio, and an ``is_decaying`` flag.

    ``is_decaying`` is True when the first-half Sharpe is positive and the second half keeps
    less than ``min_ratio`` of it — the edge faded out-of-sample.
    """
    r = returns.dropna()
    n = len(r)
    h = n // 2
    first = _sharpe(r.iloc[:h], periods_per_year)
    second = _sharpe(r.iloc[h:], periods_per_year)
    ratio = (second / first) if first > 0 else float("nan")
    is_decaying = bool(first > 0 and second < min_ratio * first)
    return {
        "first_half_sharpe": first,
        "second_half_sharpe": second,
        "decay_ratio": ratio,
        "is_decaying": is_decaying,
    }


def deployability_metrics(
    weights: pd.DataFrame,
    bundle: Mapping[str, pd.DataFrame],
    *,
    periods_per_year: int = 252,
) -> dict[str, object]:
    """Bundle the F4 deployability numbers for a weight book — for the promotion funnel.

    Returns ``annual_turnover`` and a ``decay`` dict always; adds ``capacity_usd`` when the
    bundle carries a ``volume`` panel (ADV = close x volume). Lazy imports avoid an import cycle
    through the model/data layers.
    """
    from quant.data.liquidity import dollar_volume
    from quant.model.ensemble import signal_returns

    close = bundle["close"]
    returns = close.pct_change(fill_method=None)
    book_ret = signal_returns({"b": weights}, returns)["b"]
    out: dict[str, object] = {
        "annual_turnover": annual_turnover(weights, periods_per_year=periods_per_year),
        "decay": sharpe_decay(book_ret, periods_per_year=periods_per_year),
    }
    volume = bundle.get("volume")
    if volume is not None:
        adv = dollar_volume(close, volume).rolling(21).mean()
        out["capacity_usd"] = capacity_usd(weights, adv)
    return out


def decay_gate(
    returns: pd.Series,
    *,
    min_ratio: float = 0.5,
    blocking: bool = False,
    periods_per_year: int = 252,
) -> GateResult:
    """Gate on out-of-sample edge decay (advisory WARN by default; ``blocking`` → FAIL).

    FAILs/WARNs when the second-half Sharpe keeps less than ``min_ratio`` of the first half.
    """
    d = sharpe_decay(returns, periods_per_year=periods_per_year, min_ratio=min_ratio)
    if d["is_decaying"]:
        sev = Severity.FAIL if blocking else Severity.WARN
        return GateResult(
            "decay",
            sev,
            f"OOS Sharpe decayed: {d['first_half_sharpe']:.2f} -> {d['second_half_sharpe']:.2f} "
            f"(< {min_ratio:g}x)",
            d,
        )
    return GateResult("decay", Severity.OK, "no material decay", d)
