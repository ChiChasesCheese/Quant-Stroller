"""IntradayStore: partitioned parquet, full BarStore protocol, minute bars."""

from __future__ import annotations

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.intraday_store import IntradayStore

_COLS = ["ts", "open", "high", "low", "close", "volume"]
_SYM = Symbol(market="crypto", kind="spot", code="BTC/USDT")


def _bars(times: list[str], close: list[float]) -> pd.DataFrame:
    ts = pd.to_datetime(times, utc=True)
    return pd.DataFrame(
        {"ts": ts, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    )[_COLS]


def test_write_read_roundtrip_minute_bars(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    n = store.write_bars(
        _SYM, "1m", _bars(["2024-06-03 13:30", "2024-06-03 13:31"], [100.0, 101.0])
    )
    assert n == 2
    df = store.read_bars(_SYM, "1m")
    assert list(df.columns) == _COLS
    assert df["close"].tolist() == [100.0, 101.0]
    assert df["ts"].dt.tz is not None
    assert df["ts"].iloc[1] == pd.Timestamp("2024-06-03 13:31", tz="UTC")


def test_partition_path_uses_safe_code(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    store.write_bars(_SYM, "1m", _bars(["2024-06-03 13:30"], [100.0]))
    # BTC/USDT -> BTC_USDT directory, parquet partitioned by market/kind/code/tf
    assert (tmp_path / "crypto" / "spot" / "BTC_USDT" / "1m" / "bars.parquet").exists()


def test_dedup_on_rewrite(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    store.write_bars(_SYM, "1m", _bars(["2024-06-03 13:30", "2024-06-03 13:31"], [100.0, 101.0]))
    store.write_bars(_SYM, "1m", _bars(["2024-06-03 13:31", "2024-06-03 13:32"], [101.5, 102.0]))
    df = store.read_bars(_SYM, "1m")
    assert df["ts"].dt.strftime("%H:%M").tolist() == ["13:30", "13:31", "13:32"]
    assert df.set_index("ts")["close"].iloc[1] == 101.5  # last write wins


def test_read_range_filter(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    store.write_bars(
        _SYM, "1m", _bars(["2024-06-03 13:30", "2024-06-03 13:31", "2024-06-03 13:32"], [1, 2, 3])
    )
    df = store.read_bars(
        _SYM,
        "1m",
        start=pd.Timestamp("2024-06-03 13:31", tz="UTC"),
        end=pd.Timestamp("2024-06-03 13:32", tz="UTC"),
    )
    assert df["close"].tolist() == [2.0, 3.0]


def test_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    assert store.coverage(_SYM, "1m") == (None, None)
    store.write_bars(_SYM, "1m", _bars(["2024-06-03 13:30", "2024-06-03 13:35"], [1, 2]))
    lo, hi = store.coverage(_SYM, "1m")
    assert lo == pd.Timestamp("2024-06-03 13:30", tz="UTC")
    assert hi == pd.Timestamp("2024-06-03 13:35", tz="UTC")


def test_fetched_envelope_and_record(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    assert store.fetched_envelope(_SYM, "1m") == (None, None)
    s = pd.Timestamp("2024-06-03 00:00", tz="UTC").to_pydatetime()
    e = pd.Timestamp("2024-06-04 00:00", tz="UTC").to_pydatetime()
    store.record_fetch(_SYM, "1m", s, e)
    lo, hi = store.fetched_envelope(_SYM, "1m")
    assert lo == s and hi == e


def test_read_missing_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    df = store.read_bars(_SYM, "1m")
    assert df.empty
    assert list(df.columns) == _COLS
