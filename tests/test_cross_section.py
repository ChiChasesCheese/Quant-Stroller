"""Market-agnostic cross-sectional factors — write once, run on any UniversePanel's close."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import idio_vol, low_ivol_long, low_vol_long


def test_low_vol_long_holds_the_calmest_long_only() -> None:
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    a = 100 * (1.001 ** np.arange(40))  # steady drift -> low vol
    b = 100 * (1 + 0.05 * ((-1.0) ** np.arange(40)))  # zig-zag -> high vol
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    w = low_vol_long(close, lookback=10, frac=0.5)
    assert (w.to_numpy() >= 0).all()  # long-only, no shorts
    assert w.iloc[-1].sum() == pytest.approx(1.0)  # fully invested
    assert w.iloc[-1]["A"] > w.iloc[-1]["B"]  # the calm name is held over the volatile one


def _synthetic_market_and_names(n: int = 400, seed: int = 7) -> tuple[pd.DataFrame, pd.Series]:
    """Two names sharing one market factor + distinct idiosyncratic noise levels.

    * ``M`` is the market itself.
    * ``H`` has HIGH beta but ZERO idio noise → high TOTAL vol, LOW idio vol.
    * ``L`` has LOW beta but LARGE idio noise → low total vol, HIGH idio vol.

    Precisely the case that flips total-vol's ordering — the discriminating case
    between ``low_vol_long`` and ``low_ivol_long``.
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    rm = rng.normal(0.0, 0.02, n)
    r_high = 2.0 * rm  # high beta, zero idio → all systematic
    r_low = 0.1 * rm + rng.normal(0.0, 0.03, n)  # low beta, large idio noise
    close_market = 100.0 * np.exp(np.cumsum(rm))
    close_high_beta = 100.0 * np.exp(np.cumsum(r_high))
    close_low_beta = 100.0 * np.exp(np.cumsum(r_low))
    return (
        pd.DataFrame({"H": close_high_beta, "L": close_low_beta}, index=idx),
        pd.Series(close_market, index=idx),
    )


def test_idio_vol_shape_and_causality() -> None:
    close, mkt = _synthetic_market_and_names(n=120)
    ivol = idio_vol(close, mkt, lookback=30)
    assert list(ivol.columns) == ["H", "L"]
    assert ivol.index.equals(close.index)
    # first `lookback` rows are NaN (rolling window not yet full)
    assert ivol.iloc[:30].isna().all().all()
    # after warmup: finite, non-negative
    tail = ivol.iloc[30:]
    assert np.isfinite(tail.to_numpy()).all()
    assert (tail.to_numpy() >= 0).all()


def test_idio_vol_flips_total_vol_ordering() -> None:
    """A high-beta all-systematic name (H) has LOWER idio vol than a low-beta high-idio
    name (L), even though H has higher TOTAL vol. This is the specific case where
    idio-vol ranking must disagree with total-vol ranking; if it doesn't, the residual
    computation is picking up beta variance instead of removing it."""
    close, mkt = _synthetic_market_and_names()
    r = close.pct_change()
    total_vol_high = float(r["H"].iloc[-100:].std())
    total_vol_low = float(r["L"].iloc[-100:].std())
    assert total_vol_high > total_vol_low  # H has HIGHER total vol

    ivol = idio_vol(close, mkt, lookback=60)
    assert float(ivol["H"].iloc[-1]) < float(ivol["L"].iloc[-1])  # LOWER idio vol


def test_low_ivol_long_picks_the_low_idio_name() -> None:
    close, mkt = _synthetic_market_and_names()
    w = low_ivol_long(close, mkt, lookback=60, frac=0.5)  # top half → 1 name
    assert (w.to_numpy() >= 0).all()  # long-only
    latest = w.iloc[-1]
    assert latest.sum() == pytest.approx(1.0)
    assert latest["H"] > latest["L"]  # H (low idio vol) is chosen


def test_low_ivol_long_lookahead_truncation_invariant() -> None:
    """Truncating the tail must not change weights on the earlier bars — the same
    causality condition the harness's truncation_invariance_gate enforces."""
    rng = np.random.default_rng(42)
    idx = pd.date_range("2020-01-01", periods=250, freq="D", tz="UTC")
    rm = rng.normal(0.0, 0.01, 250)
    names = {}
    for i in range(6):
        beta = 0.5 + 0.3 * i
        idio = rng.normal(0.0, 0.005 + 0.003 * i, 250)
        names[f"N{i}"] = 100.0 * np.exp(np.cumsum(beta * rm + idio))
    close = pd.DataFrame(names, index=idx)
    market = pd.Series(100.0 * np.exp(np.cumsum(rm)), index=idx)

    full = low_ivol_long(close, market, lookback=60, frac=0.34)
    trunc = low_ivol_long(close.iloc[:-30], market.iloc[:-30], lookback=60, frac=0.34)
    pd.testing.assert_frame_equal(full.iloc[:-30], trunc, check_freq=False)


def test_low_ivol_long_empty_panel_stays_flat() -> None:
    """Robustness: an all-NaN panel produces a fully-flat weight frame — no NaN weights."""
    idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    empty = pd.DataFrame(index=idx, columns=["A", "B"], dtype=float)
    market = pd.Series(100.0, index=idx)
    w = low_ivol_long(empty, market, lookback=5, frac=0.5)
    assert w.shape == (10, 2)
    assert (w.to_numpy() == 0.0).all()  # no data → zero exposure everywhere
