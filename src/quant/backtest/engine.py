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

from collections.abc import Callable
from typing import Protocol

import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics

# NOTE: ``purged_embargo_split`` is imported lazily inside ``oos_returns`` rather than
# at module level. ``quant.experiment`` eagerly imports ``harness`` (which imports this
# module), so a top-level import here creates an order-dependent circular import when
# ``quant.backtest.engine`` is the first module loaded. The lazy import keeps this
# module standalone-importable (e.g. by ``intraday_engine``) without changing behavior.

SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


class BacktestEngine(Protocol):
    """Turn a signal + data bundle into OOS returns and the realized OOS panels.

    Returns ``(oos_returns, oos_weights, oos_asset_returns)``: the portfolio
    return series, the per-fold held-weight panel, and the same-day asset-return
    panel aligned to those weights. The latter two feed ``trades_from_weights``
    for trade-quality stats. Implementations MUST be causal (no lookahead).
    """

    def oos_returns(
        self,
        signal_fn: SignalFn,
        bundle: dict[str, pd.DataFrame],
        *,
        n_folds: int,
        embargo: int,
        fee: float | pd.DataFrame,
    ) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]: ...


class SimEngine(Protocol):
    """Single-pass simulation seam: a weight signal + bars -> equity/metrics.

    Distinct from :class:`BacktestEngine` (the purged/embargo *research* seam).
    This is the narrow contract the **differential** harness compares on — a
    signal's target weights are simulated into an equity curve in one pass, no
    folds. ``VectorEngine`` and ``VectorbtEngine`` both satisfy it, so running one
    signal through both and comparing metrics is an apples-to-apples cross-check of
    the hand-rolled engine against a mass-validated library. Implementations MUST
    be causal (weight decided at ``t`` earns ``t+1``'s return).
    """

    def run(
        self,
        signal: pd.Series,
        bars: pd.DataFrame,
        *,
        periods_per_year: int = 252,
    ) -> BacktestResult: ...


def session_returns(close: pd.DataFrame) -> pd.DataFrame:
    """Bar-to-bar returns with cross-session (non-trading-gap) returns masked to 0.

    For intraday data, a return at bar ``t`` is kept only when the gap from ``t-1``
    is within 1.5x the modal bar interval; otherwise it spans a session boundary
    (overnight/weekend) and is zeroed — so an intraday-flat strategy never books a
    jump it could not have traded. Market-agnostic: a no-op for 24/7 series.

    Per-name NaN runs (halts) are gap-aware: the ffill makes the resumption bar carry
    the full return since the last valid close instead of a NaN callers would silently
    skip (dense data is byte-identical)."""
    rets = close.ffill().pct_change(fill_method=None)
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

    ``session_aware=True`` masks cross-session (overnight/weekend) returns via
    :func:`session_returns` — the intraday mode (this absorbed the former
    ``IntradaySessionEngine``); the default is daily close-to-close.
    """

    def __init__(self, *, fee_bps: float = 0.0, session_aware: bool = False) -> None:
        self.fee_bps = fee_bps
        self.session_aware = session_aware

    def run(
        self,
        signal: pd.Series,
        bars: pd.DataFrame,
        *,
        periods_per_year: int = 252,
    ) -> BacktestResult:
        """Single-pass simulation (the :class:`SimEngine` seam) — for the shadow
        differential cross-check, not the research gate.

        Rebalances to target weight ``signal[t]`` at bar ``t``'s close and earns the
        next bar's return; ``fee_bps`` is charged on the traded weight delta. Same
        causal alignment and cost basis as ``VectorbtEngine`` (single-sourced), so any
        divergence between the two is a real finding, not a convention mismatch.
        Metrics via our own ``compute_metrics`` so annualisation matches other engines.

        Halted bars (NaN close) are honest by construction — a defect the differential
        harness caught on first run (vectorbt booked a -6.4% resumption gap this engine
        silently dropped): no order executes on a halted bar (the held weight is frozen,
        so no turnover fee), and the resumption bar books the full gap return since the
        last tradeable close — a position held through a suspension really does eat that
        jump.
        """
        close = bars["close"].astype(float)
        w = signal.reindex(close.index).fillna(0.0).astype(float)
        tradeable = close.notna()
        # Orders only execute on tradeable bars: through a halt the held weight is
        # frozen (signal changes there are unexecutable — no position change, no fee).
        w = w.where(tradeable).ffill().fillna(0.0)
        # Gap-aware returns (single-sourced with ``oos_returns``): the resumption bar
        # carries the full gap since the last tradeable close instead of a NaN
        # silently filled to zero.
        rets = close.ffill().pct_change(fill_method=None).fillna(0.0)
        gross = w.shift(1).fillna(0.0) * rets
        turnover = w.diff().abs().fillna(w.abs())
        cost = turnover * (self.fee_bps / 1e4)
        net = gross - cost
        equity = (1.0 + net).cumprod().rename("equity")
        return compute_metrics(equity, periods_per_year=periods_per_year)

    def oos_returns(
        self,
        signal_fn: SignalFn,
        bundle: dict[str, pd.DataFrame],
        *,
        n_folds: int,
        embargo: int,
        fee: float | pd.DataFrame,
    ) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
        """Out-of-sample portfolio returns plus the realized OOS weight/return panels.

        The weight panel is each fold's held positions (``w_test``) and the return
        panel the same-day asset returns aligned to those weights; concatenated over
        folds they feed ``trades_from_weights`` for trade-quality stats. No lookahead.

        Panel NaN semantics (differential-harness finding, 2026-07-12): returns are
        gap-aware — a position held through a NaN run books the full resumption gap
        since the last valid close (previously ``(w * rets).sum`` silently skipped the
        NaN resumption return, so a -10% halt gap vanished from the gate). Weight
        *execution* is deliberately unchanged: on a panel, NaN can mean PIT index exit
        (still tradeable — the exit trade and its fee must stand), so no halt-freeze is
        applied here, unlike single-name :meth:`run`.
        """
        from quant.experiment.splits import purged_embargo_split

        close = bundle["close"]
        pieces: list[pd.Series] = []
        weight_pieces: list[pd.DataFrame] = []
        return_pieces: list[pd.DataFrame] = []
        # Gap-aware (ffill) so a held position books the resumption gap; dense panels
        # are byte-identical (ffill is a no-op without NaNs).
        rets = (
            session_returns(close)
            if self.session_aware
            else close.ffill().pct_change(fill_method=None)
        )
        for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
            win = {k: v.loc[: test.max()] for k, v in bundle.items()}
            w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
            w_test = w.loc[test]
            dw = w_test.diff().abs().fillna(0.0)
            if isinstance(fee, pd.DataFrame):
                # per-(date, asset) cost fraction — realistic, name-specific
                cost = (dw * fee.reindex(index=dw.index, columns=dw.columns).fillna(0.0)).sum(
                    axis=1
                )
            else:
                cost = dw.sum(axis=1) * fee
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
