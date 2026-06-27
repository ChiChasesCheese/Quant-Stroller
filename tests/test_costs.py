from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.costs import (
    corwin_schultz_spread_bps,
    realistic_cost_bps,
    sqrt_impact_bps,
)


def _bars(n: int = 60, cols: int = 3, hl: float = 0.01, seed: int = 0):  # type: ignore[no-untyped-def]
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


def test_corwin_schultz_positive_and_wider_hl_costs_more() -> None:
    h_narrow, l_narrow, _, _ = _bars(hl=0.005)
    h_wide, l_wide, _, _ = _bars(hl=0.03)
    narrow = corwin_schultz_spread_bps(h_narrow, l_narrow).dropna()
    wide = corwin_schultz_spread_bps(h_wide, l_wide).dropna()
    assert (narrow >= 0).all().all()  # spreads are non-negative
    assert wide.mean().mean() > narrow.mean().mean()  # wider high-low => wider spread


def test_corwin_schultz_floor() -> None:
    h, low, _, _ = _bars(hl=0.0001)  # almost no range
    s = corwin_schultz_spread_bps(h, low, min_bps=0.5).dropna()
    assert (s >= 0.5 - 1e-9).all().all()  # floored


def test_sqrt_impact_monotone_in_aum() -> None:
    _, _, close, volume = _bars()
    small = sqrt_impact_bps(close, volume, aum=1e6).dropna()
    big = sqrt_impact_bps(close, volume, aum=1e8).dropna()
    assert big.mean().mean() > small.mean().mean()  # bigger order => more impact


def test_run_experiment_accepts_cost_panel(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment.harness import run_experiment

    h, low, close, volume = _bars(n=600, cols=6)
    panel = realistic_cost_bps(h, low, close, volume, aum=1e7)

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(20, fill_method=None)
        w = (r.rank(axis=1, ascending=False) <= 2).astype(float)
        return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    res = run_experiment(
        sig,
        {"close": close},
        family="cost_panel",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
        fee_bps=panel,
    )
    assert res.verdict in {"PASS", "REJECT"}  # per-name cost panel drives the harness


def test_realistic_cost_combines_and_floors() -> None:
    h, low, close, volume = _bars(hl=0.02)
    cost = realistic_cost_bps(h, low, close, volume, aum=1e7).dropna()
    spread = corwin_schultz_spread_bps(h, low).dropna()
    common = cost.index.intersection(spread.index)
    assert (cost.loc[common] >= spread.loc[common] - 1e-9).all().all()  # cost >= spread alone
    assert list(cost.columns) == list(close.columns)


def test_fixed_spread_overrides_corwin_schultz() -> None:
    h, low, close, volume = _bars(hl=0.03)  # wide range -> CS would be large
    cs = realistic_cost_bps(h, low, close, volume, aum=1e6).dropna()
    fixed = realistic_cost_bps(h, low, close, volume, aum=1e6, spread_bps=1.5).dropna()
    assert fixed.mean().mean() < cs.mean().mean()  # calibrated 1.5bps << CS on volatile names
    assert (fixed >= 1.5 - 1e-9).all().all()  # at least the fixed half-spread
