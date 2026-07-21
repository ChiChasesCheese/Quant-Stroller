"""CostModel Protocol seam — FlatCost / RealisticCost lift the isinstance fee fork.

Mirror: tests/backtest/test_costs.py + tests/backtest/test_engine.py.
Hermetic; no network. Ticket qs-1yp.19 / advanced.md candidate 3.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.costs import (
    CostModel,
    ExecutionStyleCost,
    FlatCost,
    PanelCost,
    ProfileCost,
    RealisticCost,
    as_cost_model,
    realistic_cost_bps,
)
from quant.backtest.engine import VectorEngine
from quant.backtest.execution import ExecutionModel
from quant.experiment.harness import run_experiment


def _bars(
    n: int = 80, cols: int = 3, hl: float = 0.01, seed: int = 0
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )
    high = close * (1 + hl)
    low = close * (1 - hl)
    volume = pd.DataFrame(1e6, index=idx, columns=close.columns)
    return high, low, close, volume


def _dw(close: pd.DataFrame) -> pd.DataFrame:
    """Synthetic absolute weight-change panel (already abs'd, like VectorEngine)."""
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    w.iloc[10:] = 1.0 / close.shape[1]
    return w.diff().abs().fillna(0.0)


def test_flat_and_realistic_satisfy_protocol() -> None:
    flat: CostModel = FlatCost(5.0)
    realistic: CostModel = RealisticCost(aum=1e7)
    assert callable(flat.cost)
    assert callable(realistic.cost)


def test_flat_cost_matches_scalar_fraction_path() -> None:
    _, _, close, _ = _bars()
    dw = _dw(close)
    bars = {"close": close}
    got = FlatCost(5.0).cost(dw, bars)
    expected = dw.sum(axis=1) * (5.0 / 1e4)
    pd.testing.assert_series_equal(got, expected)


def test_panel_cost_matches_dataframe_fraction_path() -> None:
    _, _, close, _ = _bars()
    dw = _dw(close)
    bps = pd.DataFrame(7.5, index=close.index, columns=close.columns)
    got = PanelCost(bps).cost(dw, {"close": close})
    fee = bps.reindex(index=dw.index, columns=dw.columns).fillna(0.0) / 1e4
    expected = (dw * fee).sum(axis=1)
    pd.testing.assert_series_equal(got, expected)


def test_as_cost_model_lifts_float_and_panel() -> None:
    assert isinstance(as_cost_model(5.0), FlatCost)
    panel = pd.DataFrame([[1.0, 2.0]])
    assert isinstance(as_cost_model(panel), PanelCost)


def test_realistic_cost_matches_precomputed_panel() -> None:
    high, low, close, volume = _bars(n=120, hl=0.02)
    dw = _dw(close)
    bars = {"high": high, "low": low, "close": close, "volume": volume}
    model = RealisticCost(aum=1e7)
    got = model.cost(dw, bars)
    panel = realistic_cost_bps(high, low, close, volume, aum=1e7)
    fee = panel.reindex(index=dw.index, columns=dw.columns).fillna(0.0) / 1e4
    expected = (dw * fee).sum(axis=1)
    pd.testing.assert_series_equal(got, expected)


def test_vector_engine_cost_model_matches_fee_fraction() -> None:
    """Deletion test: CostModel path must reproduce the legacy fee= fraction path."""
    high, low, close, volume = _bars(n=600, cols=6)
    bundle = {
        "close": close,
        "high": high,
        "low": low,
        "volume": volume,
        "earnings_yield": close * 0.05,
    }

    def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        ey = b["earnings_yield"]
        top = ey.rank(axis=1, ascending=False) <= 2
        w = top.astype(float)
        return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    via_fee, _, _ = VectorEngine().oos_returns(sig, bundle, n_folds=5, embargo=21, fee=5.0 / 1e4)
    via_model, _, _ = VectorEngine().oos_returns(
        sig, bundle, n_folds=5, embargo=21, cost_model=FlatCost(5.0)
    )
    pd.testing.assert_series_equal(via_fee, via_model)


def test_run_experiment_cost_model_bytes_stable_vs_fee_bps(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Default fee_bps path and explicit FlatCost(5) must agree byte-for-byte."""
    _, _, close, _ = _bars(n=600, cols=6)

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(20, fill_method=None)
        w = (r.rank(axis=1, ascending=False) <= 2).astype(float)
        return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    bundle = {"close": close}
    kwargs = dict(
        family="cost_model_proto",
        lookback=20,
        holding=5,
        n_trials=3,
    )
    default = run_experiment(sig, bundle, ledger_root=tmp_path / "a", **kwargs)
    flat = run_experiment(
        sig,
        bundle,
        ledger_root=tmp_path / "b",
        cost_model=FlatCost(5.0),
        **kwargs,
    )
    assert default.sharpe == flat.sharpe
    assert default.verdict == flat.verdict


def test_run_experiment_accepts_realistic_cost_model(tmp_path) -> None:  # type: ignore[no-untyped-def]
    high, low, close, volume = _bars(n=600, cols=6, hl=0.02)
    bundle = {"close": close, "high": high, "low": low, "volume": volume}

    def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = b["close"].pct_change(20, fill_method=None)
        w = (r.rank(axis=1, ascending=False) <= 2).astype(float)
        return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    res = run_experiment(
        sig,
        bundle,
        family="realistic_cost_model",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        cost_model=RealisticCost(aum=1e7),
    )
    assert res.verdict in {"PASS", "REJECT"}


def test_cost_model_protocol_reserves_borrow_axis() -> None:
    """HTB/borrow is a reserved future adapter axis (qs-1yp.12) — documented on Protocol."""
    doc = CostModel.__doc__ or ""
    assert "borrow" in doc.lower() or "HTB" in doc


def test_profile_cost_matches_flat_from_measured_bps() -> None:
    """ProfileCost is the adapter from core.cost_model measurement → drag seam."""
    _, _, close, _ = _bars()
    dw = _dw(close)
    model = ProfileCost("us.stock", "central")
    got = model.cost(dw, {"close": close})
    expected = dw.sum(axis=1) * (model.bps / 1e4)
    pd.testing.assert_series_equal(got, expected)
    assert model.bps > 0.0


def test_execution_style_cost_wraps_execution_model() -> None:
    _, _, close, _ = _bars()
    dw = _dw(close)
    em = ExecutionModel.from_market("crypto.perp", style="taker")
    model: CostModel = ExecutionStyleCost(em)
    got = model.cost(dw, {"close": close})
    expected = dw.sum(axis=1) * (em.cost_bps() / 1e4)
    pd.testing.assert_series_equal(got, expected)
