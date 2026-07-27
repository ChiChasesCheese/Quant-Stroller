"""Portfolio-combo primitives: blend several sleeve weight books into one book.

The cross-sectional factors in :mod:`quant.alpha.cross_section` each emit a (date x code) weight
panel. A *combo* assembles a handful of those sleeves into one book — the ``book`` stack. The
honest question a combo must answer is whether de-correlated sleeves buy a √breadth Sharpe bonus;
the naive equal-weight / IC-weighted answer is historically bad (main scoreboard's ``capstone`` /
``model_ic_combine`` at -0.83 / -1.15). This module supplies the two ingredients for a *correct*
answer — a correlation diagnosis (is there any independent breadth at all?) and inverse-volatility
(risk-parity) weighting — plus a cost-driven hold-extension to fight the turnover wall.

Every primitive is strictly causal (trailing, ``shift(1)`` where a lag is needed), so a combo built
from them passes the harness truncation-invariance gate exactly as a single factor does."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd


def _month_start_flags(idx: pd.DatetimeIndex) -> np.ndarray:
    """First trading day of each month, decided from the *prior* bar's month (strictly causal —
    it does not shift when future bars are truncated). Mirrors ``cross_section._month_start``."""
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def sleeve_returns(weights: pd.DataFrame, asset_rets: pd.DataFrame) -> pd.Series:
    """Realized per-bar return of a weight book: ``r(t) = Σ w(t-1) · ret(t)``.

    The weight is formed on ``t-1`` and earns the asset return on ``t`` (the engine's one-bar
    convention), so this is causal — a future return can never move an earlier sleeve return."""
    aligned = asset_rets.reindex(index=weights.index, columns=weights.columns)
    return (weights.shift(1) * aligned).sum(axis=1)


def inverse_vol_weights(
    sleeve_rets: Mapping[str, pd.Series],
    *,
    vol_lookback: int = 126,
    min_periods: int | None = None,
    rebalance: bool = True,
) -> pd.DataFrame:
    """Risk-parity (inverse-volatility) sleeve weights ``alpha_i(t)`` — a (date x sleeve) panel.

    Each sleeve's weight is proportional to the inverse of its trailing ``vol_lookback`` return
    volatility, **lagged one bar** (``shift(1)``) so only history known before ``t`` is used, then
    normalized to sum to 1 across sleeves each day. With ``rebalance=True`` the weights are held
    fixed between the first trading day of each month (recomputed on month starts, forward-filled),
    matching the monthly cadence of the underlying sleeves and keeping combo-level turnover low.

    A lower-vol sleeve gets a bigger weight; two sleeves with a 1:2 vol ratio split ~2:1."""
    min_periods = min_periods or max(2, vol_lookback // 2)
    rets = pd.DataFrame(dict(sleeve_rets))
    vol = rets.rolling(vol_lookback, min_periods=min_periods).std().shift(1)
    inv = 1.0 / vol.where(vol > 0.0)
    alpha = inv.div(inv.sum(axis=1), axis=0)
    if rebalance:
        idx = alpha.index
        assert isinstance(idx, pd.DatetimeIndex)
        flags = _month_start_flags(idx)
        alpha = alpha.copy()
        alpha.iloc[~flags] = np.nan
        alpha = alpha.ffill()
    return alpha.fillna(0.0)


def combine_sleeves(
    sleeve_weights: Mapping[str, pd.DataFrame], alpha: pd.DataFrame
) -> pd.DataFrame:
    """Blend sleeve weight books into one: ``W(t) = Σ_i alpha_i(t) · w_i(t)``.

    ``alpha`` is the (date x sleeve) mixing panel from :func:`inverse_vol_weights` (or any custom
    scheme, e.g. equal weight); ``sleeve_weights`` maps the same sleeve names to their (date x code)
    weight books. Books are aligned to the union of codes and to ``alpha``'s index, and the alpha of
    each sleeve is broadcast across that sleeve's codes."""
    idx = alpha.index
    cols: list[str] = []
    for w in sleeve_weights.values():
        for c in w.columns:
            if c not in cols:
                cols.append(c)
    combined = pd.DataFrame(0.0, index=idx, columns=cols)
    for name, w in sleeve_weights.items():
        if name not in alpha.columns:
            continue
        a = alpha[name].reindex(idx)
        wa = w.reindex(index=idx, columns=cols).mul(a, axis=0)
        combined = combined.add(wa, fill_value=0.0)
    return combined


def equal_weights(sleeve_rets: Mapping[str, pd.Series], index: pd.DatetimeIndex) -> pd.DataFrame:
    """The naive 1/N mixing panel — the control against which risk-parity is judged."""
    names = list(sleeve_rets.keys())
    return pd.DataFrame(1.0 / len(names), index=index, columns=names)


def extend_hold(weights: pd.DataFrame, *, months: int = 3) -> pd.DataFrame:
    """Rebalance a monthly weight book only every ``months``-th month start (hold the basket
    longer), forward-filling between — a cost-driven turnover cut. Causal: the decision to
    rebalance is a month-start flag from prior bars only, so no lookahead is introduced."""
    idx = weights.index
    assert isinstance(idx, pd.DatetimeIndex)
    flags = _month_start_flags(idx)
    month_ordinal = np.cumsum(flags) - 1  # 0-based month index per row
    keep = flags & (month_ordinal % months == 0)
    out = weights.copy()
    out.iloc[~keep] = np.nan
    return out.ffill().fillna(0.0)


def sleeve_corr(sleeve_rets: Mapping[str, pd.Series], *, freq: str = "ME") -> pd.DataFrame:
    """Pairwise correlation of sleeve returns at ``freq`` (default monthly) — the breadth check.

    Compounds each sleeve's per-bar returns to period returns before correlating, so the diagnosis
    is on the rebalance-horizon returns that actually drive a monthly book (not noisy daily marks).
    Identical sleeves correlate 1.0; independent sleeves ~0 (the √breadth-bonus precondition)."""
    rets = pd.DataFrame(dict(sleeve_rets))
    periodic = (1.0 + rets).resample(freq).prod() - 1.0
    return periodic.corr()


def annual_turnover(weights: pd.DataFrame, *, periods_per_year: int = 252) -> float:
    """Annualized one-way turnover: mean per-bar ``½·Σ|Δw|`` scaled by ``periods_per_year``.

    A fraction — 1.0 means the book is replaced once per year on average. The headline cost knob:
    a reversal book turns over many times a year, a monthly low-risk book a handful. Canonical
    definition for the whole repo; :mod:`quant.experiment.capacity` re-exports this one (qs-1vg6).

    **The NaN contract**, because a (date x code) weight panel has two different kinds of hole:

    * a NaN *cell* on a bar that has other data = the name is outside that day's PIT universe,
      so we hold **none** of it. Filling it with 0 is the point: a name joining or leaving the
      universe is a real trade we pay for, and skipping the cell would model it as free.
    * an **all-NaN bar** = no observation for that day at all. It is dropped, not zero-filled —
      reading a data hole as "flat book" invents a liquidation and a re-entry that never happened.
    * the **first surviving bar** has no prior book to difference against, so it is excluded from
      the mean rather than scored as a 0-turnover bar (which would drag the mean by ``(N-1)/N``).

    A book with fewer than two observed bars has no measurable turnover and returns ``nan``."""
    book = weights.dropna(how="all").fillna(0.0)
    # min_count=1 keeps the first (all-NaN diff) row NaN instead of a spurious 0-turnover bar.
    one_way = 0.5 * book.diff().abs().sum(axis=1, min_count=1)
    return float(one_way.mean(skipna=True) * periods_per_year)
