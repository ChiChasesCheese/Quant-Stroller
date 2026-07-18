"""quant.alpha.clock_phase — crypto clock-mark predictability (hermetic, no network).

Pins: (1) phase encoding from bar timestamps only; (2) no lookahead / truncation
invariance; (3) planted phase effect is detectable while scrambled clocks are null;
(4) family is distinct from rejected ``intraday_reversal_*``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.clock_phase import (
    FAMILY,
    ClockPhase,
    clock_bucket,
    clock_phase_signal,
    clock_phase_weights,
    meets_cost_wall,
    phase_dummies,
)
from quant.data.quality import Severity
from quant.experiment.gates import truncation_invariance_gate


def _minute_index(n: int, start: str = "2024-01-01 00:00:00") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="1min", tz="UTC")


def _bars_from_close(close: pd.Series) -> pd.DataFrame:
    """Minimal OHLCV frame; open=prior close, volume=1."""
    c = close.astype(float)
    o = c.shift(1).fillna(c.iloc[0])
    return pd.DataFrame(
        {
            "ts": c.index,
            "open": o.to_numpy(),
            "high": np.maximum(o.to_numpy(), c.to_numpy()),
            "low": np.minimum(o.to_numpy(), c.to_numpy()),
            "close": c.to_numpy(),
            "volume": 1.0,
        },
        index=c.index,
    )


def _planted_close(n: int = 3 * 24 * 60, mark_bps: float = 8.0, seed: int = 0) -> pd.Series:
    """1m closes with a planted positive return on the bar *after* each top-of-hour.

    Matches the engine's ``signal.shift(1)``: signal fires on the hour-mark bar,
    the tradeable leg is the next minute. Detection tests therefore compare
    forward returns after ``sig > 0``.
    """
    idx = _minute_index(n)
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0, 1e-4, size=n)
    on_hour = (idx.minute == 0) & (idx.second == 0)
    # Plant on the bar immediately following a round mark (tradeable after signal).
    after_mark = np.roll(on_hour, 1)
    after_mark[0] = False
    rets = np.where(after_mark, mark_bps / 1e4, rets)
    px = 100.0 * np.cumprod(1.0 + rets)
    return pd.Series(px, index=idx, name="BTC")


# --------------------------------------------------------------------------- encoding


def test_clock_bucket_hour_5m_15m() -> None:
    idx = pd.DatetimeIndex(
        [
            "2024-01-01 00:00:00",
            "2024-01-01 00:05:00",
            "2024-01-01 00:14:00",
            "2024-01-01 00:15:00",
            "2024-01-01 01:00:00",
        ],
        tz="UTC",
    )
    hour = clock_bucket(idx, grain="hour")
    assert list(hour) == [0, 0, 0, 0, 1]

    five = clock_bucket(idx, grain="5m")
    # minutes 0,5,14,15,0 → buckets 0,1,2,3,0 within the hour (minute // 5)
    assert list(five) == [0, 1, 2, 3, 0]

    fifteen = clock_bucket(idx, grain="15m")
    assert list(fifteen) == [0, 0, 0, 1, 0]


def test_phase_dummies_are_one_hot() -> None:
    idx = _minute_index(60)
    d = phase_dummies(idx, grain="5m")
    assert d.shape == (60, 12)  # 60/5 = 12 buckets per hour
    assert (d.sum(axis=1) == 1.0).all()
    assert set(d.dtypes) == {np.dtype("float64")}


def test_clock_phase_factor_matches_signal() -> None:
    close = _planted_close(120)
    bars = _bars_from_close(close)
    fac = ClockPhase(grain="hour", long_on_mark=True)
    assert fac.name.startswith("crypto_clock_phase")
    s = clock_phase_signal(bars, grain="hour", long_on_mark=True)
    pd.testing.assert_series_equal(fac.compute(bars), s, check_names=False)


# --------------------------------------------------------------------------- no lookahead


def test_truncation_gate_passes_clock_phase_and_catches_leaky() -> None:
    close = _planted_close(500)
    panel = close.to_frame("BTC")
    bundle = {"close": panel}

    clean = truncation_invariance_gate(
        lambda b: clock_phase_weights(b, grain="hour"), bundle, truncate=30
    )
    assert clean.severity is Severity.OK

    def _leaky(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        # Pure one-bar lookahead: trade the sign of the *next* return.
        # Truncating the panel flips the terminal NaN pattern → FAIL.
        c = b["close"]
        return c.pct_change(fill_method=None).shift(-1).fillna(0.0)

    leaky = truncation_invariance_gate(_leaky, bundle, truncate=30)
    assert leaky.severity is Severity.FAIL


def test_signal_uses_only_timestamp_not_future_prices() -> None:
    """Perturbing a future close must leave every earlier signal byte-identical."""
    close = _planted_close(200)
    bars = _bars_from_close(close)
    base = clock_phase_signal(bars, grain="hour")
    bars2 = bars.copy()
    bars2.loc[bars2.index[-1], "close"] = float(bars2["close"].iloc[-1]) * 1.5
    pert = clock_phase_signal(bars2, grain="hour")
    pd.testing.assert_series_equal(base.iloc[:-1], pert.iloc[:-1])


# --------------------------------------------------------------------------- planted vs scrambled


def test_planted_hour_mark_effect_is_detectable() -> None:
    close = _planted_close(n=5 * 24 * 60, mark_bps=10.0, seed=1)
    bars = _bars_from_close(close)
    sig = clock_phase_signal(bars, grain="hour", long_on_mark=True)
    # Next-bar return earned when signal is +1 (engine shifts signal by 1; here we
    # evaluate the contemporaneous mark→next minute as the tradeable leg).
    fwd = close.pct_change(fill_method=None).shift(-1)
    on = fwd[sig > 0].dropna()
    off = fwd[sig == 0].dropna()
    assert len(on) > 20
    assert float(on.mean()) > float(off.mean()) + 5e-5


def test_scrambled_clocks_nullify_predictability() -> None:
    close = _planted_close(n=5 * 24 * 60, mark_bps=10.0, seed=2)
    bars = _bars_from_close(close)
    # Scramble wall-clock minutes while keeping the price path — phase no longer
    # aligns with the planted marks.
    rng = np.random.default_rng(42)
    scrambled_ts = bars["ts"] + pd.to_timedelta(rng.integers(0, 59, size=len(bars)), unit="m")
    bars_scr = bars.copy()
    bars_scr["ts"] = scrambled_ts
    bars_scr = bars_scr.set_index(pd.DatetimeIndex(scrambled_ts, tz="UTC"), drop=False)
    # Reindex close to the scrambled index for a fair fwd comparison.
    close_scr = pd.Series(close.to_numpy(), index=bars_scr.index)
    sig = clock_phase_signal(bars_scr, grain="hour", long_on_mark=True)
    fwd = close_scr.pct_change(fill_method=None).shift(-1)
    on = fwd[sig > 0].dropna()
    off = fwd[sig == 0].dropna()
    # Scramble should destroy the planted edge (mean gap collapses).
    assert abs(float(on.mean()) - float(off.mean())) < 3e-4


# --------------------------------------------------------------------------- family / cost wall


def test_family_distinct_from_intraday_reversal() -> None:
    assert FAMILY == "crypto_clock_phase"
    assert "intraday_reversal" not in FAMILY
    doc = __import__("quant.alpha.clock_phase", fromlist=["*"]).__doc__ or ""
    assert "intraday_reversal" in doc.lower() or "intraday reversal" in doc.lower()
    assert "clock" in doc.lower()


def test_cost_wall_requires_gross_at_least_2x_spread() -> None:
    # crypto.perp central ~ taker+slip ≈ 10 bps one-way; single-trade rule = 2x.
    assert meets_cost_wall(20.0, one_way_spread_bps=10.0) is True
    assert meets_cost_wall(19.9, one_way_spread_bps=10.0) is False
    with pytest.raises(ValueError):
        meets_cost_wall(-1.0, one_way_spread_bps=10.0)


def test_weights_unit_gross_on_marks() -> None:
    close = _planted_close(180).to_frame("BTC")
    w = clock_phase_weights({"close": close}, grain="hour")
    assert w.shape == close.shape
    on = (close.index.minute == 0) & (close.index.second == 0)
    np.testing.assert_allclose(w.loc[on].abs().sum(axis=1), 1.0, atol=1e-9)
    assert (w.loc[~on].abs().sum(axis=1) == 0.0).all()
