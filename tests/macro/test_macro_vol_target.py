"""MacroVolTarget: forward-aware vol targeting — sizes down ahead of macro stress."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.macro.overlay import MacroVolTarget


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _bundle(idx: pd.DatetimeIndex, vol: float = 0.01, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    px = 100 * (1 + pd.Series(rng.normal(0, vol, len(idx)), index=idx)).cumprod()
    return {"close": pd.DataFrame({"SPX": px})}


def test_from_macro_builds_forward_aware_target() -> None:
    idx = _idx(400)
    n = np.arange(400)
    term = pd.Series(np.where(n < 200, 1.0, -1.0), index=idx)  # curve inverts in 2nd half
    vix = pd.Series(np.where(n < 200, 15.0, 45.0), index=idx)  # VIX spikes in 2nd half
    credit = pd.Series(np.linspace(0.0, 0.5, 400), index=idx)  # credit widens
    mvt = MacroVolTarget.from_macro(term, vix, credit, target_vol=0.10)
    assert isinstance(mvt, MacroVolTarget)
    assert mvt.risk_off.dtype == bool
    assert not mvt.risk_off.iloc[:150].any()  # risk-on early (and during warmup)
    assert mvt.risk_off.iloc[300:].any()  # risk-off once all flags fire
    out = mvt(pd.DataFrame({"SPX": 1.0}, index=idx), _bundle(idx))
    assert out.shape == (400, 1)


def test_risk_off_sizes_down_more() -> None:
    idx = _idx(200)
    bundle = _bundle(idx)
    w = pd.DataFrame({"SPX": 1.0}, index=idx)
    risk_off = pd.Series(False, index=idx)
    risk_off.iloc[100:] = True  # second half flagged risk-off

    out = MacroVolTarget(risk_off, target_vol=0.10, window=63, boost=0.5).apply(w, bundle)
    on_mean = out["SPX"].iloc[80:100].mean()
    off_mean = out["SPX"].iloc[120:140].mean()
    assert off_mean < on_mean  # boosted vol estimate -> smaller positions in risk-off


def test_callable_constructfn_signature() -> None:
    idx = _idx(120)
    bundle = _bundle(idx)
    w = pd.DataFrame({"SPX": 1.0}, index=idx)
    overlay = MacroVolTarget(pd.Series(False, index=idx), target_vol=0.10)
    out = overlay(w, bundle)  # used as construct=overlay
    assert list(out.columns) == ["SPX"]
    assert len(out) == len(idx)


def test_macro_vol_target_is_causal() -> None:
    idx = _idx(200)
    bundle = _bundle(idx)
    w = pd.DataFrame({"SPX": 1.0}, index=idx)
    rng = np.random.default_rng(2)
    risk_off = pd.Series(rng.integers(0, 2, 200).astype(bool), index=idx)

    base = MacroVolTarget(risk_off, target_vol=0.10).apply(w, bundle)
    b2 = _bundle(idx)
    b2["close"].iloc[-1, 0] *= 2.0  # perturb the last price only
    perturbed = MacroVolTarget(risk_off, target_vol=0.10).apply(w, b2)
    pd.testing.assert_frame_equal(base.iloc[:-1], perturbed.iloc[:-1])


def test_max_leverage_clips_scale() -> None:
    """Quiet book + high target_vol would lever up; max_leverage caps the scale."""
    idx = _idx(200)
    bundle = _bundle(idx, vol=0.001, seed=1)
    w = pd.DataFrame({"SPX": 1.0}, index=idx)
    risk_off = pd.Series(False, index=idx)
    uncapped = MacroVolTarget(risk_off, target_vol=0.10, window=63).apply(w, bundle)
    capped = MacroVolTarget(risk_off, target_vol=0.10, window=63, max_leverage=1.0).apply(w, bundle)
    warm_uncapped = uncapped["SPX"].iloc[80:].dropna()
    warm_capped = capped["SPX"].iloc[80:].dropna()
    assert warm_uncapped.max() > 1.0
    assert warm_capped.max() <= 1.0 + 1e-9
