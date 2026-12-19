"""`ohlc_sanity` must not FAIL on floating-point dust, but real violations must still FAIL
(qs-ohlctol).

Incident-driven. `_check_ohlc` used to compare with **no tolerance** (`high < close` etc.), while
adjusted prices reach the four fields through different arithmetic paths -- close is the
adjustment anchor, open/high/low are scaled -- so on bars where `high` and `close` are
mathematically equal, the comparison fails by an ULP or two. Measured in the raw US zone:

    SPY / QQQ / EEM / LQD / IEF / TLT / DBC / VNQ  all FAIL
    violation size 1e-15 absolute / 1e-16 relative

`raise_if_failed` is fatal, so **the most liquid names in the universe were unusable on any path
that goes through audit_bars**, for nothing but rounding noise.

This is not loosening the criterion: real OHLC violations (vendor misprints, an unadjusted split
leaking into one column) are of order 1e-4 relative or larger, a dozen-plus orders of magnitude
above this floor -- the lower half of this file pins exactly that.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.quality import Severity, audit_bars


def _bars(n: int = 400, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(5)
    close = price * np.cumprod(1 + rng.normal(0.0004, 0.01, n))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close * 0.999,
            "high": close * 1.004,
            "low": close * 0.996,
            "close": close,
            "volume": np.full(n, 1e6),
        }
    )


def _ohlc_check(df: pd.DataFrame):  # type: ignore[no-untyped-def]
    return next(c for c in audit_bars(df).checks if c.name == "ohlc_sanity")


def test_clean_bars_pass() -> None:
    assert _ohlc_check(_bars()).severity is Severity.OK


def test_one_ulp_of_dust_does_not_fail() -> None:
    """The real-world shape: high == close mathematically, off by an ULP after rescaling."""
    df = _bars()
    # make high exactly equal to close, then nudge it down by one ULP on a few bars
    df.loc[df.index[:20], "high"] = df.loc[df.index[:20], "close"]
    for i in df.index[:20]:
        df.at[i, "high"] = np.nextafter(df.at[i, "high"], -np.inf)
    assert df.loc[df.index[:20], "high"].lt(df.loc[df.index[:20], "close"]).all(), "setup failed"
    assert _ohlc_check(df).severity is Severity.OK, "ULP dust must not be a fatal data verdict"


def test_a_real_violation_still_fails() -> None:
    """A vendor misprint / unadjusted field is orders of magnitude larger and must still FAIL."""
    df = _bars()
    df.at[df.index[100], "high"] = df.at[df.index[100], "close"] * 0.99  # high 1% BELOW close
    check = _ohlc_check(df)
    assert check.severity is Severity.FAIL
    assert check.detail["high_violations"] >= 1


def test_the_tolerance_scales_with_price_level() -> None:
    """It must mean the same thing on a $3 ETF and a $600 index — hence relative, not absolute."""
    for price in (3.0, 600.0):
        df = _bars(price=price)
        df.loc[df.index[:10], "high"] = df.loc[df.index[:10], "close"]
        for i in df.index[:10]:
            df.at[i, "high"] = np.nextafter(df.at[i, "high"], -np.inf)
        assert _ohlc_check(df).severity is Severity.OK, f"dust failed at price {price}"
        # and a 0.5% violation is caught at either price level
        bad = df.copy()
        bad.at[bad.index[50], "low"] = bad.at[bad.index[50], "close"] * 1.005
        assert _ohlc_check(bad).severity is Severity.FAIL, f"real violation missed at {price}"
