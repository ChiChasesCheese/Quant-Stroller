"""NpzMatrixSource: read the fornax .npz (tickers x times) matrices into the bars contract."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.npz_matrix_src import NpzMatrixSource

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 10, tzinfo=UTC)
_DATES = ["2024-01-02", "2024-01-03", "2024-01-04"]


def _make_market(
    root: Path,
    tickers: list[str],
    dates: list[str],
    close: list[list[float]],
    *,
    fields: dict[str, list[list[float]]] | None = None,
    price_field: str = "adjusted_close",
) -> None:
    """Write a synthetic npz market dir: pairs.txt + timestamps.npy + <field>.npz (tickers x times).

    ``price_field`` is where the close matrix lands — ``adjusted_close`` for equities, ``close``
    for the FX dir which ships no adjusted_close.npz."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "pairs.txt").write_text("\n".join(tickers) + "\n")
    np.save(root / "timestamps.npy", np.array(dates, dtype="datetime64[ns]"))
    np.savez(root / f"{price_field}.npz", data=np.array(close, dtype=float))
    for name, mat in (fields or {}).items():
        np.savez(root / f"{name}.npz", data=np.array(mat, dtype=float))


def test_fetch_bars_returns_ticker_series(tmp_path: Path) -> None:
    _make_market(tmp_path, ["AAA", "BBB"], _DATES, [[10.0, 11.0, 12.0], [20.0, 21.0, 22.0]])
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.BBB"), _START, _END)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert bars["close"].tolist() == [20.0, 21.0, 22.0]
    assert str(bars["ts"].dt.tz) == "UTC"
    assert bars["ts"].is_monotonic_increasing


def test_ohlcv_fields_come_from_their_matrices(tmp_path: Path) -> None:
    _make_market(
        tmp_path,
        ["AAA"],
        _DATES,
        [[10.0, 11.0, 12.0]],
        fields={
            "open": [[9.0, 10.0, 11.0]],
            "high": [[10.5, 11.5, 12.5]],
            "low": [[8.5, 9.5, 10.5]],
            "volume": [[100.0, 200.0, 300.0]],
        },
    )
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)
    assert bars["open"].tolist() == [9.0, 10.0, 11.0]
    assert bars["high"].tolist() == [10.5, 11.5, 12.5]
    assert bars["low"].tolist() == [8.5, 9.5, 10.5]
    assert bars["volume"].tolist() == [100.0, 200.0, 300.0]


def test_missing_ohlv_falls_back_to_close_and_zero_volume(tmp_path: Path) -> None:
    _make_market(tmp_path, ["AAA"], _DATES, [[10.0, 11.0, 12.0]])
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)
    assert bars["open"].tolist() == bars["close"].tolist() == [10.0, 11.0, 12.0]
    assert bars["high"].tolist() == bars["low"].tolist() == [10.0, 11.0, 12.0]
    assert bars["volume"].tolist() == [0.0, 0.0, 0.0]


def test_fetch_bars_filters_to_window(tmp_path: Path) -> None:
    _make_market(tmp_path, ["AAA"], _DATES, [[10.0, 11.0, 12.0]])
    bars = NpzMatrixSource(tmp_path).fetch_bars(
        Symbol.parse("us.stock.AAA"), datetime(2024, 1, 4, tzinfo=UTC), _END
    )
    assert bars["close"].tolist() == [12.0]


def test_missing_ticker_returns_empty_with_schema(tmp_path: Path) -> None:
    _make_market(tmp_path, ["AAA"], _DATES, [[10.0, 11.0, 12.0]])
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.ZZZ"), _START, _END)
    assert bars.empty
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_rejects_non_daily(tmp_path: Path) -> None:
    import pytest

    _make_market(tmp_path, ["AAA"], _DATES, [[10.0, 11.0, 12.0]])
    with pytest.raises(ValueError):
        NpzMatrixSource(tmp_path).fetch_bars(
            Symbol.parse("us.stock.AAA"), _START, _END, timeframe="1m"
        )


def test_falls_back_to_close_npz_when_no_adjusted_close(tmp_path: Path) -> None:
    # the FX dir ships only close.npz (no adjusted_close.npz) — both accessors must still work
    _make_market(
        tmp_path,
        ["EURUSD", "GBPUSD"],
        _DATES,
        [[1.1, 1.2, 1.3], [1.3, 1.4, 1.5]],
        price_field="close",
    )
    src = NpzMatrixSource(tmp_path, market_full="fx.spot")
    bars = src.fetch_bars(Symbol.parse("fx.spot.EURUSD"), _START, _END)
    assert bars["close"].tolist() == [1.1, 1.2, 1.3]
    panel = src.close_panel(tickers=["EURUSD", "GBPUSD"])
    assert set(panel.columns) == {"EURUSD", "GBPUSD"}
    assert panel["GBPUSD"].tolist() == [1.3, 1.4, 1.5]


def test_available_tickers_lists_pairs(tmp_path: Path) -> None:
    _make_market(tmp_path, ["AAA", "BBB", "CCC"], _DATES, [[1.0] * 3] * 3)
    assert NpzMatrixSource(tmp_path).available_tickers() == ["AAA", "BBB", "CCC"]


def test_drops_unlisted_rows_nan_and_nonpositive_close(tmp_path: Path) -> None:
    # the matrix pads with NaN outside a name's quoted history; 0 is not a real trade either.
    # fetch_bars must return only the genuine trading history.
    _make_market(
        tmp_path,
        ["AAA"],
        ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
        [[float("nan"), 11.0, 0.0, 12.0]],
    )
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)
    assert bars["close"].tolist() == [11.0, 12.0]
    assert bars["ts"].dt.day.tolist() == [3, 5]


def test_close_panel_selects_liquid_and_filters_short(tmp_path: Path) -> None:
    _make_market(
        tmp_path,
        ["AAA", "BBB", "CCC", "DDD"],
        ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
        [
            [10.0, 11.0, 12.0, 13.0],  # mid dollar-vol
            [20.0, 21.0, 22.0, 23.0],  # top dollar-vol
            [1.0, 1.0, 1.0, 1.0],  # tiny dollar-vol -> dropped by top_n
            [float("nan"), float("nan"), float("nan"), 9.0],  # 1 obs -> dropped by min_days
        ],
        fields={"volume": [[1000.0] * 4, [1000.0] * 4, [1.0] * 4, [1000.0] * 4]},
    )
    panel = NpzMatrixSource(tmp_path).close_panel(top_n=2, min_days=2)
    assert set(panel.columns) == {"AAA", "BBB"}  # CCC by liquidity, DDD by min_days
    assert panel["BBB"].tolist() == [20.0, 21.0, 22.0, 23.0]
    assert panel["AAA"].tolist() == [10.0, 11.0, 12.0, 13.0]
    assert str(panel.index.tz) == "UTC"


def test_close_panel_restricts_to_explicit_tickers(tmp_path: Path) -> None:
    # an explicit whitelist (e.g. the G10 FX crosses) bypasses liquidity ranking
    _make_market(
        tmp_path,
        ["AAA", "BBB", "CCC"],
        _DATES,
        [[10.0, 11.0, 12.0], [20.0, 21.0, 22.0], [30.0, 31.0, 32.0]],
        fields={"volume": [[1.0] * 3, [1.0] * 3, [9999.0] * 3]},
    )
    panel = NpzMatrixSource(tmp_path).close_panel(tickers=["AAA", "CCC", "ZZZ"])
    assert set(panel.columns) == {"AAA", "CCC"}  # ZZZ absent from market, ignored
    assert panel["AAA"].tolist() == [10.0, 11.0, 12.0]


def test_close_panel_preserves_pre_listing_nans_rather_than_filling_them(tmp_path: Path) -> None:
    # a name that lists late keeps NaN cells before listing (not filled, not row-dropped).
    # this is a *fill* rule, not delisting coverage — the two were conflated until qs-5kkj;
    # dead tickers never enter the matrix at all (see NpzMatrixSource's docstring).
    _make_market(
        tmp_path,
        ["AAA", "BBB"],
        ["2024-01-02", "2024-01-03", "2024-01-04"],
        [[10.0, 11.0, 12.0], [float("nan"), 21.0, 22.0]],
    )
    panel = NpzMatrixSource(tmp_path).close_panel(min_days=1)
    assert bool(pd.isna(panel["BBB"].iloc[0]))
    assert panel["BBB"].iloc[1:].tolist() == [21.0, 22.0]


def test_supports_configured_market_only(tmp_path: Path) -> None:
    src = NpzMatrixSource(tmp_path, market_full="us.stock")
    assert src.supports(Symbol.parse("us.stock.AAA"))
    assert not src.supports(Symbol.parse("cn.stock.000001"))
    assert NpzMatrixSource(tmp_path, market_full="crypto.spot").supports(
        Symbol.parse("crypto.spot.BTC")
    )


def test_ohlcv_panels_are_aligned_with_vwap(tmp_path: Path) -> None:
    _make_market(
        tmp_path,
        ["AAA", "BBB"],
        _DATES,
        [[10.0, 11.0, 12.0], [20.0, 21.0, 22.0]],
        fields={
            "open": [[9.0, 10.0, 11.0], [19.0, 20.0, 21.0]],
            "high": [[11.0, 12.0, 13.0], [21.0, 22.0, 23.0]],
            "low": [[8.0, 9.0, 10.0], [18.0, 19.0, 20.0]],
            "volume": [[100.0, 200.0, 300.0], [400.0, 500.0, 600.0]],
        },
    )
    p = NpzMatrixSource(tmp_path).ohlcv_panels()
    assert {"open", "high", "low", "close", "volume", "vwap"} <= set(p)
    # every field shares the same (dates x tickers) grid so correlation(open, close) aligns
    for f in ("open", "high", "low", "close", "volume", "vwap"):
        assert set(p[f].columns) == {"AAA", "BBB"}
        assert list(p[f].columns) == list(p["close"].columns)  # identical column order
        assert p[f].index.equals(p["close"].index)
    assert p["close"]["AAA"].tolist() == [10.0, 11.0, 12.0]
    # vwap falls back to typical price (H+L+C)/3 when no turnover matrix exists
    assert p["vwap"]["AAA"].iloc[0] == pytest.approx((11.0 + 8.0 + 10.0) / 3)
