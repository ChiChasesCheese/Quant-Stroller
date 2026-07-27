"""The BacktestEngine seam: how a signal's weights become OOS returns.

``run_experiment`` is the single chokepoint every backtest goes through, but the
*simulation* behind it — turning a weight panel into out-of-sample portfolio
returns — is one swappable adapter behind this narrow interface. ``VectorEngine``
is the default: a vectorized purged/embargo walk-forward (weights x returns minus
turnover x cost). Any alternative simulation implementing the same ``oos_returns``
contract drops in behind this interface unchanged; execution-fidelity backtests
(real fills / slippage / commissions) live behind the separate ``NautilusEngine``,
the e2e gate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

import pandas as pd

from quant.core.research import SignalFn, purged_embargo_split

if TYPE_CHECKING:
    from quant.backtest.costs import CostModel

# Re-export for callers that historically imported ``SignalFn`` from this module.
__all__ = ["BacktestEngine", "SignalFn", "VectorEngine", "session_returns"]


class BacktestEngine(Protocol):
    """Turn a signal + data bundle into OOS returns and the realized OOS panels.

    Returns ``(oos_returns, oos_weights, oos_asset_returns)``: the portfolio
    return series, the per-fold held-weight panel, and the same-day asset-return
    panel aligned to those weights. The latter two feed ``trades_from_weights``
    for trade-quality stats. Implementations MUST be causal (no lookahead).

    Cost: prefer ``cost_model=`` (:class:`~quant.backtest.costs.CostModel`); legacy
    ``fee=`` (fraction or fraction panel) is lifted via
    :func:`~quant.backtest.costs.fee_fraction_as_cost_model` when ``cost_model`` is
    omitted. Custom engines may keep accepting only ``fee=``.
    """

    def oos_returns(
        self,
        signal_fn: SignalFn,
        bundle: dict[str, pd.DataFrame],
        *,
        n_folds: int,
        embargo: int,
        fee: float | pd.DataFrame = 0.0,
        cost_model: CostModel | None = None,
    ) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]: ...


def session_returns(close: pd.DataFrame) -> pd.DataFrame:
    """Bar-to-bar returns with cross-session (non-trading-gap) returns masked to 0.

    For intraday data, a return at bar ``t`` is kept only when the gap from ``t-1``
    is within 1.5x the modal bar interval; otherwise it spans a session boundary
    (overnight/weekend) and is zeroed — so an intraday-flat strategy never books a
    jump it could not have traded. Market-agnostic: a no-op for 24/7 series."""
    rets = close.pct_change(fill_method=None)
    gaps = close.index.to_series().diff()
    modal = gaps.median()
    valid = pd.Series((gaps <= 1.5 * modal).to_numpy(), index=close.index)
    return rets.where(valid, 0.0).fillna(0.0)


class VectorEngine:
    """Default adapter: a vectorized purged/embargo walk-forward simulation.

    For each fold the signal is computed on data up to the test window, shifted
    one bar (causal), then ``weights x returns - turnover x cost`` gives the fold
    return. ``fee`` is a flat fraction (``float``) or a per-(date, asset) fraction
    panel (``DataFrame``). Folds are concatenated into the returned panels.

    Turnover is measured against the book carried across the fold boundary, so the
    first bar of a fold is charged like any other bar: fold 1 pays to enter from cash,
    later folds pay the rebalance out of the previous fold's closing weights. (Charging
    nothing there made every entry free — an outright subsidy for low-turnover books.)

    ``session_aware=True`` masks cross-session (overnight/weekend) returns via
    :func:`session_returns` — the intraday mode (this absorbed the former
    ``IntradaySessionEngine``); the default is daily close-to-close.

    Cost application goes through :class:`~quant.backtest.costs.CostModel` only —
    the float-vs-panel ``isinstance`` fork is inside the adapters, not here.
    """

    def __init__(self, *, session_aware: bool = False) -> None:
        self.session_aware = session_aware

    def oos_returns(
        self,
        signal_fn: SignalFn,
        bundle: dict[str, pd.DataFrame],
        *,
        n_folds: int,
        embargo: int,
        fee: float | pd.DataFrame = 0.0,
        cost_model: CostModel | None = None,
    ) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
        """Out-of-sample portfolio returns plus the realized OOS weight/return panels.

        The weight panel is each fold's held positions (``w_test``) and the return
        panel the same-day asset returns aligned to those weights; concatenated over
        folds they feed ``trades_from_weights`` for trade-quality stats. No lookahead.
        """
        from quant.backtest.costs import fee_fraction_as_cost_model

        model = cost_model if cost_model is not None else fee_fraction_as_cost_model(fee)
        close = bundle["close"]
        pieces: list[pd.Series] = []
        weight_pieces: list[pd.DataFrame] = []
        return_pieces: list[pd.DataFrame] = []
        rets = session_returns(close) if self.session_aware else close.pct_change(fill_method=None)
        held = pd.Series(0.0, index=close.columns, dtype=float)  # book carried across folds
        for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
            win = {k: v.loc[: test.max()] for k, v in bundle.items()}
            w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
            w_test = w.loc[test]
            # The first bar of a fold is a real trade: entering from cash (fold 1) or
            # rebalancing out of the previous fold's closing book (folds 2..n). ``diff()``
            # leaves it NaN, and filling that with 0 used to make every fold entry free.
            dw = w_test.diff()
            if len(dw):
                dw.iloc[0] = w_test.iloc[0] - held.reindex(w_test.columns).fillna(0.0)
                held = w_test.iloc[-1]
            dw = dw.abs().fillna(0.0)
            cost = model.cost(dw, win)
            rets_test = rets.loc[test]
            port = (w_test * rets_test).sum(axis=1) - cost
            pieces.append(port)
            weight_pieces.append(w_test)
            return_pieces.append(rets_test)
        if not pieces:
            empty = pd.DataFrame()
            return pd.Series(dtype=float), empty, empty
        weights = pd.concat(weight_pieces).sort_index().fillna(0.0)
        returns = pd.concat(return_pieces).reindex_like(weights).fillna(0.0)
        return pd.concat(pieces), weights, returns
