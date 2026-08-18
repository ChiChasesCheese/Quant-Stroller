"""CostModel Protocol seam — FlatCost / PanelCost / ExecutionStyleCost lift the isinstance
fee fork.

Mirror: tests/backtest/test_costs.py + tests/backtest/test_engine.py.
Hermetic; no network. Ticket qs-1yp.19 / advanced.md candidate 3.

qs-6yyk.10 collapsed ``ProfileCost`` / ``RealisticCost`` — which were exactly the
``profile_cost`` factory and ``PanelCost(realistic_cost_bps(...))`` written out as classes —
onto those two factory calls. ``ExecutionStyleCost`` stayed: it wraps a real capability
(maker/taker :class:`~quant.backtest.execution.ExecutionModel` style), not a duplicate seam.
The ``*_reproduces_old_*`` tests below are the numeric-parity guard for the two that were
collapsed: each spells out the retired class's ``cost`` body verbatim (``ProfileCost`` /
``RealisticCost``) and asserts the factory path is byte-identical (``check_exact=True``,
i.e. atol=0) — the same check the pre-deletion probe ran (``np.array_equal`` True on
us/cn/crypto x three scenarios).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.costs import (
    CostModel,
    ExecutionStyleCost,
    FlatCost,
    PanelCost,
    as_cost_model,
    profile_cost,
    realistic_cost_bps,
)
from quant.backtest.engine import VectorEngine
from quant.backtest.execution import ExecutionModel
from quant.core.cost_model import cost_profile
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


def test_flat_and_panel_satisfy_protocol() -> None:
    flat: CostModel = FlatCost(5.0)
    panel: CostModel = PanelCost(pd.DataFrame([[1.0]]))
    assert callable(flat.cost)
    assert callable(panel.cost)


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


def test_panel_of_realistic_cost_bps_reproduces_old_realistic_cost() -> None:
    """``PanelCost(realistic_cost_bps(...))`` == the retired ``RealisticCost.cost`` body, atol=0."""
    high, low, close, volume = _bars(n=120, hl=0.02)
    dw = _dw(close)
    bars = {"high": high, "low": low, "close": close, "volume": volume}
    got = PanelCost(realistic_cost_bps(high, low, close, volume, aum=1e7)).cost(dw, bars)
    # -- verbatim RealisticCost.cost (aum=1e7, min_bps=0.5, impact_coef=0.1, spread_bps=None)
    panel = realistic_cost_bps(
        bars["high"],
        bars["low"],
        bars["close"],
        bars["volume"],
        aum=1e7,
        min_bps=0.5,
        impact_coef=0.1,
        spread_bps=None,
    )
    fee = panel.reindex(index=dw.index, columns=dw.columns).fillna(0.0) / 1e4
    expected = (dw * fee).sum(axis=1)
    pd.testing.assert_series_equal(got, expected, check_exact=True)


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
        cost_model=PanelCost(realistic_cost_bps(high, low, close, volume, aum=1e7)),
    )
    assert res.verdict in {"PASS", "REJECT"}


def test_cost_model_protocol_reserves_borrow_axis() -> None:
    """HTB/borrow is a reserved future adapter axis (qs-1yp.12) — documented on Protocol."""
    doc = CostModel.__doc__ or ""
    assert "borrow" in doc.lower() or "HTB" in doc


@pytest.mark.parametrize("market", ["us.stock", "cn.stock", "crypto.spot"])
@pytest.mark.parametrize("scenario", ["aggressive", "central", "conservative"])
def test_profile_cost_factory_reproduces_old_profile_cost(market: str, scenario: str) -> None:
    """``profile_cost`` == the retired ``ProfileCost`` class, atol=0, on every measured market
    and scenario. The old ``__init__`` read ``cost_profile(market, cadence).one_way_bps(scenario)``
    and ``cost`` returned ``weight_change.sum(axis=1) * (bps / 1e4)`` — spelled out here."""
    _, _, close, _ = _bars()
    dw = _dw(close)
    model = profile_cost(market, scenario)
    assert isinstance(model, FlatCost)
    got = model.cost(dw, {"close": close})
    old_bps = float(cost_profile(market, cadence="daily").one_way_bps(scenario))
    expected = dw.sum(axis=1) * (old_bps / 1e4)
    pd.testing.assert_series_equal(got, expected, check_exact=True)
    assert model.bps == old_bps > 0.0


def test_profile_cost_factory_reads_the_cadence_axis() -> None:
    """The one knob ProfileCost carried beyond FlatCost — kept on the factory."""
    minute = profile_cost("us.stock", "central", cadence="minute")
    assert minute.bps == float(cost_profile("us.stock", cadence="minute").one_way_bps("central"))
    with pytest.raises(ValueError):
        profile_cost("cn.stock", "central", cadence="minute")  # unmeasured -> raise, not reuse


@pytest.mark.parametrize(
    ("style", "fill", "chase"), [("taker", 1.0, False), ("maker", 0.6, True), ("maker", 1.0, False)]
)
def test_execution_style_cost_wraps_execution_model(style: str, fill: float, chase: bool) -> None:
    """``ExecutionStyleCost`` is a live capability (maker/taker style), not a duplicate —
    kept as a class through qs-6yyk.10. Matches the manual ``em.cost_bps()`` formula, atol=0."""
    _, _, close, _ = _bars()
    dw = _dw(close)
    em = ExecutionModel.from_market(
        "crypto.perp", style=style, maker_fill_prob=fill, chase_unfilled=chase
    )
    model: CostModel = ExecutionStyleCost(em)
    got = model.cost(dw, {"close": close})
    expected = dw.sum(axis=1) * (em.cost_bps() / 1e4)
    pd.testing.assert_series_equal(got, expected, check_exact=True)
