from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.adapter import (
    portfolio_signal_fn,
    position_from_signal,
    strategy_signal_fn,
)
from quant.strategy.base import Signal, Strategy
from quant.strategy.portfolio_base import PortfolioStrategy


def _bools(n: int, true_at: list[int]) -> pd.Series:
    s = pd.Series(False, index=range(n))
    for i in true_at:
        s.iloc[i] = True
    return s


def test_position_long_held_between_entry_and_exit() -> None:
    # entry at t1, exit at t4 -> held long on [t1, t3], flat on the exit bar onward.
    n = 6
    sig = Signal(long_entries=_bools(n, [1]), long_exits=_bools(n, [4]))
    pos = position_from_signal(sig)
    assert list(pos) == [0.0, 1.0, 1.0, 1.0, 0.0, 0.0]


def test_same_bar_entry_and_exit_is_flat() -> None:
    # PIN the convention: when an entry and an exit land on the SAME bar, exit wins.
    n = 5
    sig = Signal(long_entries=_bools(n, [1, 3]), long_exits=_bools(n, [3]))
    pos = position_from_signal(sig)
    # t1 entry -> held t1,t2; t3 is entry+exit -> exit wins -> flat at t3 onward.
    assert list(pos) == [0.0, 1.0, 1.0, 0.0, 0.0]


def test_short_side_held_negative() -> None:
    n = 6
    sig = Signal(
        long_entries=_bools(n, []),
        long_exits=_bools(n, []),
        short_entries=_bools(n, [1]),
        short_exits=_bools(n, [4]),
    )
    pos = position_from_signal(sig)
    assert list(pos) == [0.0, -1.0, -1.0, -1.0, 0.0, 0.0]


def test_combined_long_and_short() -> None:
    n = 8
    sig = Signal(
        long_entries=_bools(n, [1]),
        long_exits=_bools(n, [3]),
        short_entries=_bools(n, [4]),
        short_exits=_bools(n, [6]),
    )
    pos = position_from_signal(sig)
    # long held 1,2 ; flat 3 ; short held 4,5 ; flat 6,7
    assert list(pos) == [0.0, 1.0, 1.0, 0.0, -1.0, -1.0, 0.0, 0.0]


class _RiseStrategy(Strategy):
    """Tiny causal strategy: enter long when close rises, exit when it falls."""

    name = "rise"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        rises = (close > close.shift(1)).fillna(False)
        falls = (close < close.shift(1)).fillna(False)
        return Signal(long_entries=rises, long_exits=falls)


def _bars(dates: pd.DatetimeIndex, closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"ts": dates, "close": closes})


def test_strategy_signal_fn_matches_held_position() -> None:
    dates = pd.date_range("2021-01-04", periods=6, freq="B", tz="UTC")
    closes = [10.0, 11.0, 12.0, 11.0, 10.0, 13.0]
    bars = _bars(dates, closes)
    close_panel = pd.DataFrame({"X": closes}, index=dates)

    fn = strategy_signal_fn(_RiseStrategy(), bars, code="X")
    w = fn({"close": close_panel})

    assert list(w.columns) == ["X"]
    assert w.index.equals(close_panel.index)
    # rises at 1,2,5 -> entries; falls at 3,4 -> exits; held state = [0,1,1,0,0,1]
    assert list(w["X"]) == [0.0, 1.0, 1.0, 0.0, 0.0, 1.0]


def test_strategy_signal_fn_is_causal_under_truncation() -> None:
    # The truncation-gate property: recomputing on a future-truncated bundle yields,
    # on shared earlier dates, identical values (the strategy is causal).
    dates = pd.date_range("2021-01-04", periods=30, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    closes = (100 * np.cumprod(1 + rng.normal(0.001, 0.02, 30))).tolist()
    bars = _bars(dates, closes)
    close_panel = pd.DataFrame({"X": closes}, index=dates)

    fn = strategy_signal_fn(_RiseStrategy(), bars, code="X")
    full = fn({"close": close_panel})
    trunc = fn({"close": close_panel.iloc[:-5]})

    pd.testing.assert_frame_equal(full.loc[trunc.index], trunc)


def test_strategy_signal_fn_passes_truncation_gate() -> None:
    from quant.data.quality import Severity
    from quant.experiment.gates import truncation_invariance_gate

    dates = pd.date_range("2021-01-04", periods=60, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    closes = (100 * np.cumprod(1 + rng.normal(0.001, 0.02, 60))).tolist()
    bars = _bars(dates, closes)
    close_panel = pd.DataFrame({"X": closes}, index=dates)

    fn = strategy_signal_fn(_RiseStrategy(), bars, code="X")
    gate = truncation_invariance_gate(fn, {"close": close_panel})
    assert gate.severity is Severity.OK


# --- PortfolioStrategy -> SignalFn bridge -------------------------------------------------


def _close_panel(n: int = 60, cols: int = 5, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2021-01-04", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0005, 0.02, (n, cols)), axis=0),
        index=idx,
        columns=[f"A{i}" for i in range(cols)],
    )


class _TopReturnPortfolio(PortfolioStrategy):
    """Tiny causal multi-asset strategy: equal-weight the 2 highest trailing-5d-return names."""

    name = "topret"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        r = close.pct_change(5, fill_method=None)
        top = (r.rank(axis=1, ascending=False) <= 2).astype(float)
        return top.div(top.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def test_portfolio_signal_fn_returns_target_weights() -> None:
    close = _close_panel()
    fn = portfolio_signal_fn(_TopReturnPortfolio())
    w = fn({"close": close})
    pd.testing.assert_frame_equal(w, _TopReturnPortfolio().target_weights(close))


def test_portfolio_signal_fn_is_causal_under_truncation() -> None:
    close = _close_panel()
    fn = portfolio_signal_fn(_TopReturnPortfolio())
    full = fn({"close": close})
    trunc = fn({"close": close.iloc[:-5]})
    pd.testing.assert_frame_equal(full.loc[trunc.index], trunc)


def test_portfolio_signal_fn_passes_truncation_gate() -> None:
    from quant.data.quality import Severity
    from quant.experiment.gates import truncation_invariance_gate

    fn = portfolio_signal_fn(_TopReturnPortfolio())
    gate = truncation_invariance_gate(fn, {"close": _close_panel()})
    assert gate.severity is Severity.OK


def test_portfolio_signal_fn_flows_through_run_experiment() -> None:
    # The whole point: a multi-asset PortfolioStrategy now reaches the four robustness gates,
    # the same way a single-asset Strategy does via strategy_signal_fn.
    import tempfile
    from pathlib import Path

    from quant.experiment.harness import ExperimentResult, run_experiment

    with tempfile.TemporaryDirectory() as d:
        res = run_experiment(
            portfolio_signal_fn(_TopReturnPortfolio()),
            {"close": _close_panel(n=400)},
            family="port",
            lookback=5,
            holding=5,
            n_trials=3,
            ledger_root=Path(d),
        )
    assert isinstance(res, ExperimentResult)
    assert res.verdict in {"PASS", "REJECT"}
