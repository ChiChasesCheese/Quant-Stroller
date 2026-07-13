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

    def oos_returns(self, signal_fn, bundle, *, n_folds, embargo, fee):  # type: ignore[no-untyped-def]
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


def test_oos_returns_books_resumption_gap_for_held_position() -> None:
    """研究闸同样不许吞复牌跳空:持仓穿越 NaN 窗,复牌 bar 的 gap 必须入账。

    (差分台在 .run 抓到并修掉的同型缺陷:pct_change 跨 NaN 产 NaN,
    (w*rets).sum 跳过 NaN => 持仓的 -10% 复牌亏损凭空消失。)"""
    n = 40
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    a = pd.Series(100.0, index=idx)
    a.iloc[18:22] = np.nan  # 停牌窗
    a.iloc[22:] = 90.0  # 复牌 -10%
    close = pd.DataFrame({"A": a, "B": pd.Series(100.0, index=idx)})

    def hold_a(bundle):  # type: ignore[no-untyped-def]
        c = bundle["close"]
        w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
        w["A"] = 1.0
        return w

    oos, _w, _r = VectorEngine().oos_returns(
        hold_a, {"close": close}, n_folds=2, embargo=0, fee=0.0
    )
    total = float((1.0 + oos).prod() - 1.0)
    np.testing.assert_allclose(total, -0.10, atol=1e-9)


def test_oos_returns_index_exit_still_charges_exit_fee() -> None:
    """PIT 退出(价格永久 NaN、信号归零)≠ 停牌:退出成交照常收费——
    panel 上的 NaN 不一定是不可交易,不许把退出费吞掉。"""
    n = 40
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    a = pd.Series(100.0, index=idx)
    a.iloc[30:] = np.nan  # 永久退出
    close = pd.DataFrame({"A": a, "B": pd.Series(100.0, index=idx)})

    def exit_with_mask(bundle):  # type: ignore[no-untyped-def]
        c = bundle["close"]
        w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
        w["A"] = c["A"].notna().astype(float)  # 在市=1,退出=0
        return w

    fee = 100.0 / 1e4
    oos, _w, _r = VectorEngine().oos_returns(
        exit_with_mask, {"close": close}, n_folds=2, embargo=0, fee=fee
    )
    total = float((1.0 + oos).prod() - 1.0)
    # 价格恒定无 PnL;每折 test 窗首行 diff→NaN→0 = 建仓费按既有约定免掉,
    # 所以唯一的费就是退出费 —— 它必须在(panel 的 NaN ≠ 不可交易,退出成交要收费)
    np.testing.assert_allclose(total, -fee, rtol=1e-9)
