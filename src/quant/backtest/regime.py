"""Per-regime decomposition of a daily-return series.

``docs/reference/validation-methodology.md`` (section 6, "Regime decomposition") mandates
reporting strategy performance *separately* over historical stress windows —
2008 GFC, 2020 COVID crash, 2022 rate-hike bear — alongside the full-sample
number. The rule: a strategy whose pitch is "crisis alpha" is only credible if
2008/2022 are *measured* positive contributors, not honestly-reported negatives.
This is the freqtrade-style breakdown: slice the returns into named windows and
report each window's total return, Sharpe and max drawdown next to the whole.

Pure functions on a daily-return :class:`pandas.Series`; no I/O, no engine
coupling. Sharpe / max-drawdown reuse :func:`quant.backtest.metrics.compute_metrics`
so the numbers line up with the rest of the backtest stack.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics

# Named (start, end) stress windows as inclusive ISO date strings.
#   gfc_2008   — Global Financial Crisis: the slide from the 2007 top through the
#                March-2009 bottom (Bear Stearns / Lehman / TARP).
#   covid_2020 — the COVID crash and V-shaped snap-back (Feb peak -> Apr recovery).
#   hike_2022  — the 2022 Fed rate-hike bear market (full calendar year).
DEFAULT_REGIMES: dict[str, tuple[str, str]] = {
    "gfc_2008": ("2007-10-01", "2009-03-31"),
    "covid_2020": ("2020-02-01", "2020-04-30"),
    "hike_2022": ("2022-01-01", "2022-12-31"),
}

_COLUMNS = ["start", "end", "n_days", "total_return", "sharpe", "max_drawdown", "status"]

# qs-qqk statuses for the ``status`` column. A bare NaN row used to mean two very different
# things at once, and the difference decides what you do about it:
GRADED = "graded"
NOT_GRADED_TRAIN = "not graded (train half)"  # data exists, the scorer never reached it
NO_DATA = "no data"  # the window is outside the panel — re-slice or accept
NOT_GRADED_UNKNOWN = "not graded (coverage unknown)"  # caller gave no data_index to compare


def regime_breakdown(
    returns: pd.Series,
    regimes: dict[str, tuple[str, str]] = DEFAULT_REGIMES,
    *,
    data_index: pd.Index | None = None,
) -> pd.DataFrame:
    """One row per regime (plus a ``"full"`` row) of per-window performance.

    ``returns`` is a daily-return Series indexed by date (tz-aware or naive) — in gated research
    it is the **scored** (out-of-sample) series, not the panel. Each regime's window is sliced
    inclusively; a window that does not overlap the data yields a NaN row (``n_days == 0``,
    metrics ``NaN``) rather than a crash. The ``"full"`` row covers the entire series.

    Columns: ``start, end, n_days, total_return, sharpe, max_drawdown, status`` — where
    ``start``/``end`` are the *realized* first/last dates inside the window.

    **``status`` (qs-qqk)** exists because an empty row is ambiguous and the ambiguity is
    expensive. ``purged_embargo_split`` tiles its test folds over the back half of the series by
    design, so a 2004→2026 panel is scored only from ~2015: ``gfc_2008`` came out ``n/a`` in
    every stress table, reading exactly like "the panel does not contain 2008" when in fact the
    panel contained it and the scorer never graded it. Pass ``data_index`` (the full panel index
    the OOS series was carved out of) and the two cases separate: :data:`NOT_GRADED_TRAIN` vs
    :data:`NO_DATA`. Without ``data_index`` the function cannot tell, and says so
    (:data:`NOT_GRADED_UNKNOWN`) instead of implying the stronger claim.
    """
    returns = returns.dropna()
    rows: dict[str, dict[str, object]] = {}
    for name, (start, end) in regimes.items():
        window = _slice(returns, start, end)
        row = _row(window)
        row["status"] = GRADED if len(window) else _ungraded_status(data_index, start, end)
        rows[name] = row
    rows["full"] = {**_row(returns), "status": GRADED if len(returns) else NO_DATA}
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=_COLUMNS)


def _ungraded_status(data_index: pd.Index | None, start: str, end: str) -> str:
    """Why an empty window is empty: never scored, or never in the data at all."""
    if data_index is None or len(data_index) == 0:
        return NOT_GRADED_UNKNOWN
    lo = _align(pd.Timestamp(start), data_index)
    hi = _align(pd.Timestamp(end), data_index)
    in_data = bool(((data_index >= lo) & (data_index <= hi)).any())
    return NOT_GRADED_TRAIN if in_data else NO_DATA


def stress_report(
    returns: pd.Series,
    regimes: dict[str, tuple[str, str]] = DEFAULT_REGIMES,
    *,
    level: float = 0.05,
    data_index: pd.Index | None = None,
) -> pd.DataFrame:
    """The book stress battery: :func:`regime_breakdown` augmented with per-crisis tail risk.

    Adds ``var`` (Value-at-Risk) and ``es`` (Expected Shortfall) columns at ``level`` for each
    crisis window (and the ``"full"`` row) — the view a central risk desk reads: not just *how
    a book returned* in 2008 / COVID / 2022, but *how deep its losses ran* there. A window with
    no overlapping data yields NaN tail-risk rather than crashing; ``data_index`` is forwarded
    to :func:`regime_breakdown` so the ``status`` column says *why* (qs-qqk).
    """
    from quant.portfolio.risk_metrics import expected_shortfall, value_at_risk

    base = regime_breakdown(returns, regimes, data_index=data_index)
    clean = returns.dropna()
    windows = {name: _slice(clean, start, end) for name, (start, end) in regimes.items()}
    windows["full"] = clean
    var = {
        n: (value_at_risk(w, level=level) if not w.empty else np.nan) for n, w in windows.items()
    }
    es = {
        n: (expected_shortfall(w, level=level) if not w.empty else np.nan)
        for n, w in windows.items()
    }
    out = base.copy()
    out["var"] = pd.Series(var)
    out["es"] = pd.Series(es)
    return out


def worst_regime(breakdown: pd.DataFrame) -> str:
    """Name of the regime with the lowest Sharpe, excluding the ``"full"`` row.

    Raises :class:`ValueError` if no regime has a defined (non-NaN) Sharpe.
    """
    sharpe = breakdown.drop(index="full", errors="ignore")["sharpe"].dropna()
    if sharpe.empty:
        raise ValueError("no regime with a defined sharpe to rank")
    return str(sharpe.idxmin())


def _slice(returns: pd.Series, start: str, end: str) -> pd.Series:
    """Inclusively slice ``returns`` to ``[start, end]``, honoring index tz."""
    idx = returns.index
    lo = _align(pd.Timestamp(start), idx)
    hi = _align(pd.Timestamp(end), idx)
    return returns[(idx >= lo) & (idx <= hi)]


def _align(ts: pd.Timestamp, idx: pd.Index) -> pd.Timestamp:
    """Match a naive boundary timestamp to the tz of a (possibly tz-aware) index."""
    tz = getattr(idx, "tz", None)
    if tz is None:
        return ts
    return ts.tz_localize(tz) if ts.tzinfo is None else ts.tz_convert(tz)


def _row(window: pd.Series) -> dict[str, object]:
    """Performance row for one window; an empty window is a NaN row."""
    if window.empty:
        return {
            "start": pd.NaT,
            "end": pd.NaT,
            "n_days": 0,
            "total_return": np.nan,
            "sharpe": np.nan,
            "max_drawdown": np.nan,
        }
    metrics = _window_metrics(window)
    return {
        "start": window.index[0],
        "end": window.index[-1],
        "n_days": len(window),
        "total_return": metrics.total_return,
        "sharpe": metrics.sharpe,
        "max_drawdown": metrics.max_drawdown,
    }


def _window_metrics(returns: pd.Series) -> BacktestResult:
    """Compound a return slice into a base-1.0 equity curve and metric it.

    Prepending the 1.0 base means ``compute_metrics`` recovers the *full* return
    slice via ``pct_change`` (so ``total_return`` reflects every day, including
    the first) and measures drawdown from the start of capital.
    """
    equity = np.concatenate([[1.0], (1.0 + returns.to_numpy()).cumprod()])
    return compute_metrics(pd.Series(equity))
