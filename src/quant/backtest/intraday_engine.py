"""Session-aware intraday backtest engine.

Same ``BacktestEngine`` contract as :class:`~quant.backtest.engine.VectorEngine`
(purged/embargo walk-forward, ``weights.shift(1)`` causal execution, turnover x
fee), with one intraday-critical difference: it does **not** let a position book
a return across a non-trading gap. A daily engine's ``close.pct_change()`` would
treat the jump from one session's close to the next session's open as a tradeable
return — pure fiction intraday. This engine zeroes any return whose bar-to-bar
time gap exceeds 1.5x the modal interval, which is market-agnostic by
construction: crypto (continuous) masks nothing, US-equity RTH masks the
overnight/weekend gap at each session's first bar.

Drop it into ``run_experiment(engine=IntradaySessionEngine())`` and pass
``periods_per_year=clock.bars_per_year(calendar, timeframe)`` so metrics annualize
correctly. Strategies still clear the same gates."""

from __future__ import annotations

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.experiment.splits import purged_embargo_split


def session_returns(close: pd.DataFrame) -> pd.DataFrame:
    """Bar-to-bar returns with cross-session (non-trading-gap) returns masked to 0.

    A return at bar ``t`` is kept only when the gap from ``t-1`` is within 1.5x the
    modal bar interval; otherwise it spans a session boundary and is zeroed. The
    first bar (no prior) is 0."""
    rets = close.pct_change(fill_method=None)
    gaps = close.index.to_series().diff()
    modal = gaps.median()
    valid = pd.Series((gaps <= 1.5 * modal).to_numpy(), index=close.index)
    # Series conditional broadcasts across columns (aligned on index).
    return rets.where(valid, 0.0).fillna(0.0)


class IntradaySessionEngine:
    """Vectorized intraday engine: VectorEngine's walk-forward, gap-aware returns."""

    def oos_returns(
        self,
        signal_fn: SignalFn,
        bundle: dict[str, pd.DataFrame],
        *,
        n_folds: int,
        embargo: int,
        fee: float | pd.DataFrame,
    ) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
        close = bundle["close"]
        rets = session_returns(close)
        pieces: list[pd.Series] = []
        weight_pieces: list[pd.DataFrame] = []
        return_pieces: list[pd.DataFrame] = []
        for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
            win = {k: v.loc[: test.max()] for k, v in bundle.items()}
            w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
            w_test = w.loc[test]
            dw = w_test.diff().abs().fillna(0.0)
            if isinstance(fee, pd.DataFrame):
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
