"""`ohlc_sanity` 不得因浮点尘埃而 FAIL,但真违规必须照样 FAIL(qs-ohlctol)。

事故驱动。`_check_ohlc` 原先用**无容差**的精确比较(`high < close` 等),而复权价格到达四个字段的
算术路径不同 —— close 是复权锚点,open/high/low 是被缩放的 —— 所以在 `high` 与 `close` 数学上相等
的那些 bar 上,比较会因一两个 ULP 而失败。在 raw 美股区实测:

    SPY / QQQ / EEM / LQD / IEF / TLT / DBC / VNQ  全部 FAIL
    违规幅度 1e-15 绝对 / 1e-16 相对

`raise_if_failed` 是致命的,所以**宇宙里最流动的那批标的在任何走 audit_bars 的路径上都不可用**,
而原因只是舍入噪声。

这不是把判据放宽:真实的 OHLC 违规(供应商误印、未复权拆股漏进某一列)是 1e-4 相对量级或更大,
比这个地板高十几个数量级 —— 本文件下半部分就是钉住这一点的。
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
