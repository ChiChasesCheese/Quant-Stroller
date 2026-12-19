"""ohlcv_panels(market) — one L2 entry point across markets.

CN / US / FX / crypto each need different L1 substrates and L2 treatments (jqdata
pre_close vs raw adjusted; SP500 PIT mask vs fixed baskets), but callers (the sweep,
qlib staging, the dashboard) should ask for "the L2 OHLCV panels for market X" without
branching. This dispatcher is that seam; per-market dirty work stays behind it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from quant.data.panel import ohlcv_panels

FIELDS = {"open", "high", "low", "close", "volume", "vwap"}


def _raw(tmp_path: Path, exchange: str, codes: list[str]) -> Path:
    eod = tmp_path / "raw" / "eodhd" / "eod" / exchange
    eod.mkdir(parents=True)
    dates = pd.bdate_range("2020-01-02", periods=600)
    for code in codes:
        px = 100.0 + pd.Series(range(len(dates)), dtype=float).to_numpy() * 0.05
        pd.DataFrame(
            {
                "date": dates.strftime("%Y-%m-%d"),
                "open": px * 0.999,
                "high": px * 1.01,
                "low": px * 0.99,
                "close": px,
                "adjusted_close": px,
                "volume": [1e6] * len(dates),
            }
        ).to_parquet(eod / f"{code.replace('/', '_')}.parquet", index=False)
    return tmp_path


def test_fx_dispatch_uses_raw_basket(tmp_path: Path) -> None:
    root = _raw(tmp_path, "FOREX", ["EURUSD", "GBPUSD"])
    panels = ohlcv_panels(
        "fx.spot",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        raw_root=root,
        codes=["EURUSD", "GBPUSD"],
    )
    assert set(panels) == FIELDS
    assert list(panels["close"].columns) == ["EURUSD", "GBPUSD"]


def test_crypto_dispatch(tmp_path: Path) -> None:
    root = _raw(tmp_path, "CC", ["BTC-USD"])
    panels = ohlcv_panels(
        "crypto.spot",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        raw_root=root,
        codes=["BTC-USD"],
    )
    assert set(panels) == FIELDS
    assert "BTC-USD" in panels["close"].columns


def test_us_dispatch_applies_pit_mask(tmp_path: Path) -> None:
    root = _raw(tmp_path, "US", ["KEEP", "EXIT"])
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    lists.joinpath("US.json").write_text(
        json.dumps([{"Code": c, "Type": "Common Stock"} for c in ("KEEP", "EXIT")])
    )
    lists.joinpath("US_delisted.json").write_text("[]")
    const = tmp_path / "c.csv"
    const.write_text("ticker,start_date,end_date\nKEEP,2019-01-01,\nEXIT,2019-01-01,2020-06-01\n")
    from quant.data.universe import SP500Universe

    panels = ohlcv_panels(
        "us.stock",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        raw_root=root,
        universe=SP500Universe(path=const),
    )
    assert set(panels) == FIELDS
    late = pd.Timestamp("2020-09-01", tz="UTC")
    assert pd.isna(panels["close"].loc[late, "EXIT"])  # PIT mask applied


def test_unknown_market_rejected() -> None:
    with pytest.raises(ValueError, match="market"):
        ohlcv_panels(
            "bogus.thing", datetime(2020, 1, 1, tzinfo=UTC), datetime(2021, 1, 1, tzinfo=UTC)
        )


def test_fx_crypto_without_codes_fails_loud() -> None:
    """fx.spot/crypto.spot without codes must raise ValueError, not silently return an empty panel.

    Regression pin: previously ``codes or []`` turned None into an empty basket, which stayed
    empty all the way to the caller on a real-data host (measured on fornax: (0,0) with no
    warning at all) -- a silent empty is more dangerous than a crash.
    """
    from datetime import UTC, datetime

    import pytest

    from quant.data.panel import ohlcv_panels

    for market in ("fx.spot", "crypto.spot"):
        with pytest.raises(ValueError, match="codes"):
            ohlcv_panels(market, datetime(2020, 1, 1, tzinfo=UTC), datetime(2021, 1, 1, tzinfo=UTC))
