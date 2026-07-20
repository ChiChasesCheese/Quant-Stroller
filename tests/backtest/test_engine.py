"""The BacktestEngine seam: VectorEngine contract + dispatch through run_experiment."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.engine import BacktestEngine, VectorEngine
from quant.experiment.harness import run_experiment


def _panel(n=600, cols=6, seed=0):  # type: ignore[no-untyped-def]
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _ey(close):  # type: ignore[no-untyped-def]
    return pd.DataFrame(
        np.random.default_rng(1).normal(0.05, 0.02, close.shape),
        index=close.index,
        columns=close.columns,
    )


def value_signal(bundle):  # type: ignore[no-untyped-def]
    ey = bundle["earnings_yield"]
    top = ey.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def test_vector_engine_satisfies_protocol() -> None:
    # Structural typing: VectorEngine is usable wherever a BacktestEngine is asked for.
    eng: BacktestEngine = VectorEngine()
    assert hasattr(eng, "oos_returns")


def test_vector_engine_returns_three_aligned_panels() -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    oos, weights, asset_rets = VectorEngine().oos_returns(
        value_signal, bundle, n_folds=5, embargo=21, fee=5.0 / 10_000.0
    )
    assert isinstance(oos, pd.Series)
    assert not weights.empty
    # weights and asset returns share the exact same axes so trade stats line up
    assert weights.index.equals(asset_rets.index)
    assert list(weights.columns) == list(asset_rets.columns)


def test_vector_engine_dataframe_fee_branch_preserved() -> None:  # type: ignore[no-untyped-def]
    # The float|DataFrame fee branch is preserved: a per-(date,asset) panel fee
    # set everywhere to the scalar value reproduces the flat-scalar cost path.
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    flat, _, _ = VectorEngine().oos_returns(
        value_signal, bundle, n_folds=5, embargo=21, fee=5.0 / 10_000.0
    )
    panel_fee = pd.DataFrame(5.0 / 10_000.0, index=close.index, columns=close.columns)
    framed, _, _ = VectorEngine().oos_returns(
        value_signal, bundle, n_folds=5, embargo=21, fee=panel_fee
    )
    # a flat panel equal to the scalar reproduces the scalar path exactly
    pd.testing.assert_series_equal(flat, framed)


class _ZeroEngine:
    """A trivial custom engine: flat returns, no positions — proves dispatch."""

    def oos_returns(self, signal_fn, bundle, *, n_folds, embargo, fee=0.0, cost_model=None):  # type: ignore[no-untyped-def]
        idx = bundle["close"].index
        zeros = pd.DataFrame(0.0, index=idx, columns=bundle["close"].columns)
        return pd.Series(0.0, index=idx), zeros, zeros


def test_custom_engine_is_dispatched(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Deletion test for the seam: inject a custom engine; run_experiment must route
    # the OOS sim through it, yielding a different result than the default and the
    # injected engine's own (zero) trade book.
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    default = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "a",
    )
    injected = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "b",
        engine=_ZeroEngine(),
    )
    assert injected.sharpe != default.sharpe
    assert injected.detail["trades"]["n_trades"] == 0.0
