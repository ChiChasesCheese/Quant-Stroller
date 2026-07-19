"""CN Dragon-Tiger billboard (龙虎榜) *informed-flow* event signals.

The Shanghai/Shenzhen exchanges publish, after each session's close, the list of stocks that
triggered an abnormal-move rule (龙虎榜) together with the top buying and selling *seats* (营业部).
A seat whose ``sales_depart_name`` is the special label **"机构专用"** is an institutional order
routed through a broker's proprietary desk — its net buying is the closest public proxy for
*informed* flow on that name that day. This module is the billboard twin of
:mod:`quant.alpha.fundamental_events`: it turns the long-format billboard record frame into an
*event* stream (per-``(code, day)`` institutional net buy) and then a strictly-causal
``(date x code)`` panel a cross-sectional book can trade.

Two things are easy to get wrong and get their own zero-network unit surface:

* **Causality.** The billboard for day ``D`` is public only *after* ``D``'s close, so the earliest
  a book can act on it is the next trading day. :func:`event_panel` writes each event's value
  strictly *forward* from ``D`` (never onto ``D`` itself), for a bounded holding window — so
  truncating the future never rewrites an earlier row (the look-ahead reversal test).

* **The listing is caused by a price shock.** A name lands on the billboard *because* it just moved
  (limit-up / abnormal turnover), so raw institutional net buy is entangled with that move's own
  short-term reversal/continuation. :func:`cross_sectional_residual` orthogonalizes the signal to
  the concurrent move so what remains is informed flow, not warmed-over momentum.

A-shares cannot be shorted, so a book trades the *long* leg only; the long-minus-benchmark form is
a diagnostic of raw signal power, not an executable book (the caller enforces ``cn.stock``
no-short via :func:`quant.experiment.harness.run_experiment`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# The exact seat label that marks an institutional (proprietary-desk) order on the billboard.
# jqdata carries this as literal CJK text in ``sales_depart_name``; kept as a module constant so a
# vendor rename is a one-line change and the eval can assert the label is still present.
INST_MARKER = "机构专用"

_EVENT_COLS = ["code", "day", "net_inst"]


def institutional_net_flow(
    billboard: pd.DataFrame,
    *,
    inst_marker: str = INST_MARKER,
    normalize: bool = True,
    eps: float = 1.0,
) -> pd.DataFrame:
    """Per ``(code, day)`` institutional-seat net buy from raw billboard rows.

    ``billboard`` is the long-format seat frame with (at least) columns ``code``, ``day``,
    ``sales_depart_name``, ``buy_value``, ``sell_value`` and — when ``normalize`` — ``total_value``
    (the stock's day turnover, constant across that stock-day's seat rows). Rows whose
    ``sales_depart_name`` contains ``inst_marker`` are the institutional seats; the event value is
    sum(buy_value) minus sum(sell_value) over them. With ``normalize`` the sum is divided by the
    stock-day ``total_value`` so a big and a small name are cross-sectionally comparable (a
    dimensionless fraction of turnover); a ``total_value`` at or below ``eps`` yuan yields NaN and
    is dropped. Returns ``[code, day, net_inst]`` (``day`` untouched — the caller normalizes tz).
    """
    if billboard.empty or "sales_depart_name" not in billboard.columns:
        return pd.DataFrame(columns=_EVENT_COLS)
    name = billboard["sales_depart_name"].astype("string").fillna("")
    inst = billboard[name.str.contains(inst_marker, regex=False).to_numpy()]
    if inst.empty:
        return pd.DataFrame(columns=_EVENT_COLS)

    buy = pd.to_numeric(inst["buy_value"], errors="coerce").fillna(0.0)
    sell = pd.to_numeric(inst["sell_value"], errors="coerce").fillna(0.0)
    seats = pd.DataFrame(
        {"code": inst["code"].astype(str), "day": inst["day"], "net": (buy - sell).to_numpy()}
    )
    agg = seats.groupby(["code", "day"], as_index=False)["net"].sum()

    if normalize:
        turn = pd.DataFrame(
            {
                "code": billboard["code"].astype(str),
                "day": billboard["day"],
                "total_value": pd.to_numeric(billboard["total_value"], errors="coerce"),
            }
        )
        # total_value is the stock-day turnover repeated on every seat row → max collapses the dup.
        turn = turn.groupby(["code", "day"], as_index=False)["total_value"].max()
        agg = agg.merge(turn, on=["code", "day"], how="left")
        denom = agg["total_value"].abs()
        agg["net_inst"] = agg["net"] / denom.where(denom > eps)
    else:
        agg["net_inst"] = agg["net"]

    return (
        agg[_EVENT_COLS]
        .dropna(subset=["net_inst"])
        .sort_values(["day", "code"])
        .reset_index(drop=True)
    )


def event_panel(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    value_col: str = "net_inst",
    hold_days: int = 5,
    publish_lag: int = 1,
) -> pd.DataFrame:
    """Strictly-causal ``(date x code)`` panel: each event pulses forward for ``hold_days``.

    The billboard for day ``D`` is public only after ``D``'s close, so an event's value is written
    starting on the ``publish_lag``-th trading day *strictly after* ``D`` (``publish_lag=1`` → the
    next trading day) and held for ``hold_days`` rows, then decays to ``0``. Because a value is only
    ever written to dates later than its own ``day``, computing the panel on a truncated ``dates``
    equals the full panel restricted to those dates — no future event can leak into an earlier row.
    Overlapping events on the same code keep the most recent value (informed flow refreshes; the
    events are applied in ``day`` order). ``events`` needs columns ``code``, ``day``, ``value_col``.
    """
    codes = sorted({str(c) for c in events["code"]}) if not events.empty else []
    panel = pd.DataFrame(0.0, index=dates, columns=codes, dtype=float)
    if events.empty or len(dates) == 0:
        return panel

    day = pd.to_datetime(events["day"], utc=dates.tz is not None)
    ordered = events.assign(_day=day).sort_values("_day")
    date_vals = dates
    for code, d, val in zip(
        ordered["code"].astype(str), ordered["_day"], ordered[value_col], strict=True
    ):
        if pd.isna(val):
            continue
        start = int(date_vals.searchsorted(d, side="right")) + (publish_lag - 1)
        if start < 0 or start >= len(date_vals):
            continue
        end = min(start + hold_days, len(date_vals))
        col = panel.columns.get_loc(str(code))
        panel.iloc[start:end, col] = float(val)
    return panel


def cross_sectional_residual(signal: pd.DataFrame, control: pd.DataFrame) -> pd.DataFrame:
    """Row-wise cross-sectional residual of ``signal`` on ``control`` (single control + intercept).

    For each date row, regress the active names' ``signal`` on ``control`` across the cross-section
    and keep the residual — the component orthogonal to ``control`` (here: the concurrent listing
    move). A row with fewer than three jointly-valid *active* (non-zero signal) names, or a constant
    control, passes through unchanged. The fit uses only that row's values, so the transform is
    strictly per-date and cannot leak across time (it survives the truncation-invariance gate).
    """
    ctrl = control.reindex(index=signal.index, columns=signal.columns)
    out = signal.copy()
    sig_vals = signal.to_numpy(dtype=float)
    ctrl_vals = ctrl.to_numpy(dtype=float)
    for i in range(sig_vals.shape[0]):
        y = sig_vals[i]
        x = ctrl_vals[i]
        m = np.isfinite(y) & np.isfinite(x) & (y != 0.0)
        if int(m.sum()) < 3:
            continue
        xv = x[m]
        yv = y[m]
        xc = xv - xv.mean()
        denom = float((xc**2).sum())
        if denom == 0.0:
            continue
        beta = float((xc * (yv - yv.mean())).sum() / denom)
        alpha = float(yv.mean() - beta * xv.mean())
        resid = yv - (alpha + beta * xv)
        row = out.iloc[i].to_numpy(dtype=float)
        row[m] = resid
        out.iloc[i] = row
    return out


def rank_long_only(
    panel: pd.DataFrame, *, frac: float = 0.2, eligible: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Equal-weight long-only book of the top-``frac`` institutional net buyers each date.

    Each row ranks the ``panel`` cross-section and longs the top ``frac`` (at least one) names with
    weight ``1/k`` (rows sum to 1 when any name is active, else 0). ``eligible`` (a bool
    ``date x code`` mask, e.g. PIT index membership) restricts the tradable set. Long-only because
    A-shares cannot be shorted — the caller may additionally enforce ``cn.stock`` structure.
    """
    score = panel.where(panel != 0.0)
    if eligible is not None:
        score = score.where(eligible.reindex_like(score).fillna(False).to_numpy())
    valid = score.notna()
    n_active = valid.sum(axis=1)
    k = np.maximum(1, np.floor(n_active.to_numpy() * frac)).astype(int)
    ranks = score.rank(axis=1, ascending=False, method="first")
    kk = pd.Series(k, index=score.index)
    top = ranks.le(kk, axis=0) & valid
    weights = top.astype(float).div(kk.where(kk > 0, 1.0), axis=0)
    return weights.where(n_active.gt(0), 0.0).fillna(0.0)


def rank_long_short(
    panel: pd.DataFrame, *, frac: float = 0.2, eligible: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Long top / short bottom institutional net buyers — a **diagnostic** of raw signal power.

    Not executable in A-shares (no short); used only to read the signal's cross-sectional edge
    before the no-short constraint. Same ranking as :func:`rank_long_only`; the short leg mirrors
    the long leg so rows are dollar-neutral (sum ~0)."""
    score = panel.where(panel != 0.0)
    if eligible is not None:
        score = score.where(eligible.reindex_like(score).fillna(False).to_numpy())
    valid = score.notna()
    n_active = valid.sum(axis=1)
    k = np.maximum(1, np.floor(n_active.to_numpy() * frac)).astype(int)
    kk = pd.Series(k, index=score.index)
    hi = score.rank(axis=1, ascending=False, method="first")
    lo = score.rank(axis=1, ascending=True, method="first")
    longs = (hi.le(kk, axis=0) & valid).astype(float).div(kk.where(kk > 0, 1.0), axis=0)
    shorts = (lo.le(kk, axis=0) & valid).astype(float).div(kk.where(kk > 0, 1.0), axis=0)
    return (longs - shorts).where(n_active.gt(0), 0.0).fillna(0.0)
