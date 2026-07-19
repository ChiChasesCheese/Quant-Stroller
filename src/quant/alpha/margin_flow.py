"""CN margin-financing flow — a leveraged-sentiment cross-sectional alpha (Pod D).

A-share investors trade on margin: the exchange-published **financing balance** (融资余额,
``fin_value``) is the yuan of leveraged *long* exposure outstanding per name, and the **securities
balance** (融券余额, ``sec_value``) the (tiny, hard-to-borrow) leveraged short. The *net financing
flow* — the cross-sectional growth rate of the financing balance — is a direct read on where
leveraged bulls are piling in.

The honest catch (project memory: alt-data mostly REJECTs; a flow that co-moves with price is
disguised momentum): margin balance chases price — names that just ran up attract fresh financing.
So the *raw* net-flow score is contaminated by recent return and by size (big liquid names carry
most of the margin book). The price-orthogonal increment is the **residual** after
cross-sectionally stripping trailing returns (20/60d) and a size proxy — that residual is the only
part that could be information beyond momentum. :func:`residual_margin_flow_score` is the headline;
:func:`net_margin_flow_score` is the naked control kept only so the eval can show the gap.

These are panel operators in the :mod:`quant.alpha.cross_section` mould — ``(date x code)`` in,
``(date x code)`` score out, strictly causal (only same-or-past balances / prices) — not the
single-symbol :class:`~quant.alpha.base.Factor`, because margin flow is inherently cross-sectional
(a rank across names on a date), exactly like reversal / momentum scores. Turn a score into a book
with :func:`quant.alpha.cross_section.monthly_long` (long-only, A-share-deployable) or
``monthly_long_short`` (research upper bound). Residualization reuses
:func:`quant.risk.neutralize.neutralize_panel` — the same per-date OLS residual the F1 hook uses.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import pandas as pd

from quant.risk.neutralize import neutralize_panel


def net_margin_flow_score(fin_value: pd.DataFrame, *, lookback: int = 5) -> pd.DataFrame:
    """Raw net-financing-flow score: the trailing ``lookback``-bar percent change of each name's
    financing balance (环比增速). Positive = leveraged longs adding exposure. Strictly causal — the
    balance at ``t`` uses only balances through ``t``.

    NOTE: this is the *naked* score and co-moves with recent price (margin chases winners); it is a
    control, not the deliverable. Use :func:`residual_margin_flow_score` for the price-orthogonal
    signal. NaN balances (name not marginable on a date) propagate as NaN.
    """
    return fin_value.pct_change(lookback, fill_method=None)


def _return_exposures(close: pd.DataFrame, windows: Sequence[int]) -> dict[str, pd.DataFrame]:
    """Trailing-return exposure panels ``{"ret<w>": close.pct_change(w)}`` — the momentum axes the
    raw margin-flow score is regressed out against. Causal (each uses only close through ``t``)."""
    return {f"ret{w}": close.pct_change(w, fill_method=None) for w in windows}


def residual_margin_flow_score(
    fin_value: pd.DataFrame,
    close: pd.DataFrame,
    *,
    lookback: int = 5,
    ret_windows: Sequence[int] = (20, 60),
    size: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Price-orthogonal net financing flow — the headline signal.

    Computes the raw net flow (:func:`net_margin_flow_score`), then cross-sectionally regresses it,
    per date, on the trailing returns over ``ret_windows`` (default 20/60d momentum) plus an
    optional ``size`` exposure (e.g. log trailing dollar-volume), and returns the OLS **residual**.
    The residual is orthogonal to those axes, so what remains is the part of the leveraged-flow
    signal that is *not* just momentum or a size tilt — the only part that can be incremental alpha.

    Strictly causal: every exposure and the raw flow use only same-or-past data, and the regression
    is within a single date (no cross-date info). Both panels must share the same ``(date x code)``
    grid; exposures are reindexed onto it. Warmup dates (returns still NaN) and dates with too few
    marginable names to identify the regressors come back all-NaN.
    """
    raw = net_margin_flow_score(fin_value, lookback=lookback)
    exposures: dict[str, pd.DataFrame] = _return_exposures(close, ret_windows)
    if size is not None:
        exposures["size"] = size
    return neutralize_panel(raw, exposures, add_intercept=True)


def margin_flow_score(
    fin_value: pd.DataFrame,
    close: pd.DataFrame | None = None,
    *,
    lookback: int = 5,
    residualize: bool = True,
    ret_windows: Sequence[int] = (20, 60),
    size: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Dispatch to the residual (default, price-orthogonal) or naked net-flow score.

    ``residualize=True`` (the deliverable) requires ``close`` for the momentum exposures and returns
    :func:`residual_margin_flow_score`; ``residualize=False`` returns the naked
    :func:`net_margin_flow_score`. A single entry point so an eval can sweep the two arms through
    identical downstream weighting and gates.
    """
    if not residualize:
        return net_margin_flow_score(fin_value, lookback=lookback)
    if close is None:
        raise ValueError("residualize=True needs `close` for the return exposures")
    return residual_margin_flow_score(
        fin_value, close, lookback=lookback, ret_windows=ret_windows, size=size
    )


def short_pressure_score(sec_value: pd.DataFrame, *, lookback: int = 5) -> pd.DataFrame:
    """Companion read on the short side: trailing growth of the *securities* balance (融券余额).

    Rising securities balance = leveraged shorts building, a bearish-pressure read. In A-shares the
    borrowable pool is thin so this is usually weak/sparse; kept as an orthogonal diagnostic axis
    (and so an eval can subtract it from the financing flow for a net long-minus-short-pressure
    view). Causal, same shape as :func:`net_margin_flow_score`.
    """
    return sec_value.pct_change(lookback, fill_method=None)


def _drop_all_nan(panel: pd.DataFrame) -> pd.DataFrame:
    """Trim leading/trailing all-NaN rows and empty columns from a score panel (convenience for
    downstream weighting, which wants a dense-ish grid). Pure reshape, no value change."""
    return panel.dropna(how="all", axis=0).dropna(how="all", axis=1)


def align_grids(*panels: pd.DataFrame) -> tuple[pd.DataFrame, ...]:
    """Reindex every panel onto the shared (union date x union code) grid so
    :func:`residual_margin_flow_score` sees ``fin_value`` and ``close`` on one calendar.

    The margin (weekly-ish) and price (daily) feeds arrive on different date grids; regressing one
    on the other requires them co-registered first. Missing cells become NaN (correctly excluded
    from each date's cross-section), never forward-filled — ffilling a balance would invent flow.
    """
    if not panels:
        return ()
    idx = panels[0].index
    cols: pd.Index = panels[0].columns
    for p in panels[1:]:
        idx = idx.union(p.index)
        cols = cols.union(p.columns)
    idx = idx.sort_values()
    return tuple(p.reindex(index=idx, columns=cols) for p in panels)


def marginable_mask(
    membership: Mapping[str, pd.DataFrame] | pd.DataFrame,
    grid_index: pd.Index,
    grid_columns: pd.Index,
) -> pd.DataFrame:
    """Boolean ``(date x code)`` mask of names that are *both* index members and marginable.

    ``membership`` is either one PIT mask or ``{name: mask}`` to AND together (already-forward-
    filled member/marginable masks). Reindexed onto the score grid; cells absent from any input are
    ``False`` (excluded), so the score is only ever computed where the name is a current index
    member AND on the exchange's marginable list — no survivorship, no un-financeable names.
    """
    masks = membership.values() if isinstance(membership, Mapping) else [membership]
    out = pd.DataFrame(True, index=grid_index, columns=grid_columns)
    for m in masks:
        aligned = (
            m.reindex(index=grid_index, method="ffill")
            .reindex(columns=grid_columns, fill_value=False)
            .fillna(False)
            .astype(bool)
        )
        out &= aligned
    return out
