"""SplicedCnSource + splice_bars — THE single A-share seam (jqdata history + AkShare increment).

Every consumer reads seamless bars from this one source; the two vendors are invisible. These tests
pin (1) the OHLCV splice is return-continuous at the seam (boundary = akshare's real return, not the
adjustment-base ratio) and (2) the source stitches jqdata + a fake akshare into one frame whose
dates run past the freeze — network-free (both vendors injected).
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.cn_splice import splice_bars
from quant.data.sources.spliced_cn_src import SplicedCnSource

_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _bars(dates: list[str], close: list[float], *, factor: float = 1.0) -> pd.DataFrame:
    """A bars frame whose OHLC sit on an arbitrary adjustment base (scaled by ``factor``)."""
    c = np.array(close) * factor
    return pd.DataFrame(
        {
            "ts": pd.to_datetime(dates, utc=True),
            "open": c * 0.99,
            "high": c * 1.01,
            "low": c * 0.98,
            "close": c,
            "volume": [1000.0] * len(dates),
        }
    )


def test_splice_bars_seam_is_return_continuous() -> None:
    # jqdata base (factor 1) vs akshare base (factor 7) — a big level mismatch to catch a bad splice
    jq = _bars(["2026-06-25", "2026-06-26"], [100.0, 102.0])
    ak = _bars(["2026-06-26", "2026-06-29", "2026-06-30"], [102.0, 107.1, 108.171], factor=7.0)
    out = splice_bars(jq, ak)
    assert list(out.columns) == _COLS
    rets = out.set_index("ts")["close"].pct_change().dropna()
    boundary = rets.loc[pd.Timestamp("2026-06-29", tz="UTC")]
    assert boundary == pytest.approx(0.05)  # akshare's real +5%, NOT the ~7x base ratio


def test_splice_bars_scales_all_price_columns_but_not_volume() -> None:
    jq = _bars(["2026-06-26"], [102.0])
    ak = _bars(["2026-06-26", "2026-06-29"], [51.0, 52.02])  # half the base
    out = splice_bars(jq, ak).set_index("ts")
    row = out.loc[pd.Timestamp("2026-06-29", tz="UTC")]
    # rebase ratio 102/51 = 2.0 applied to O/H/L/C; volume passes through
    assert row["close"] == pytest.approx(104.04)
    assert row["open"] == pytest.approx(52.02 * 0.99 * 2.0)
    assert row["volume"] == 1000.0


def _src(jq_bars: pd.DataFrame, ak_bars: pd.DataFrame) -> SplicedCnSource:
    class _Jq:
        def fetch_bars(
            self, symbol: object, start: object, end: object, timeframe: str = "1d"
        ) -> pd.DataFrame:
            return jq_bars

    class _Ak:
        def fetch_bars(
            self, symbol: object, start: object, end: object, timeframe: str = "1d"
        ) -> pd.DataFrame:
            return ak_bars

    return SplicedCnSource(jq=_Jq(), ak=_Ak())  # type: ignore[arg-type]


def test_source_extends_past_freeze() -> None:
    jq = _bars(["2026-06-25", "2026-06-26"], [100.0, 102.0])
    ak = _bars(["2026-06-26", "2026-06-29"], [510.0, 515.1], factor=1.0)
    src = _src(jq, ak)
    out = src.fetch_bars(
        Symbol.parse("cn.stock.000001"),
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 7, 14, tzinfo=UTC),
    )
    assert list(out.columns) == _COLS
    assert out["ts"].max() == pd.Timestamp("2026-06-29", tz="UTC")  # ran past the freeze
    # seam continuous: 515.1/510 - 1 = +1%, rebased onto jqdata's 102 level
    assert out.set_index("ts")["close"].pct_change().dropna().iloc[-1] == pytest.approx(0.01)


def test_source_window_within_history_skips_akshare() -> None:
    jq = _bars(["2026-06-25", "2026-06-26"], [100.0, 102.0])

    class _BoomAk:
        def fetch_bars(self, *a: object, **k: object) -> pd.DataFrame:
            raise AssertionError("akshare must not be called when the window is within history")

    src = SplicedCnSource(jq=_JqStub(jq), ak=_BoomAk())  # type: ignore[arg-type]
    out = src.fetch_bars(
        Symbol.parse("cn.stock.000001"),
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 6, 26, tzinfo=UTC),  # ends at the freeze — no extension needed
    )
    assert out["ts"].max() == pd.Timestamp("2026-06-26", tz="UTC")


class _JqStub:
    def __init__(self, bars: pd.DataFrame) -> None:
        self._bars = bars

    def fetch_bars(self, *a: object, **k: object) -> pd.DataFrame:
        return self._bars
