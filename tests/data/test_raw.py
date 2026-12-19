"""quant.data.raw — the L0 EODHD data-lake loader (raw zone -> L1 bars/panels).

Synthetic lake fixture: vendor-verbatim parquet with a 2:1 split mid-series — raw
close halves (a phantom -50% "return"), adjusted_close is smooth. The loader's
``adjusted`` basis must surface the smooth series (and scale O/H/L consistently);
the ``raw`` basis must stay vendor-verbatim. This pins the WMT lesson (EODHD close
is as-traded) at the loader boundary so no research code ever re-learns it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from quant.data.raw import raw_adjustment_scale, raw_bars, raw_ohlcv_panels, raw_universe

_COLS = ["ts", "open", "high", "low", "close", "volume"]


@pytest.fixture()
def lake(tmp_path: Path) -> Path:
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    # 2:1 split between day2 and day3: raw close 100,102 | 51,52; adjusted smooth.
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "open": [99.0, 101.0, 50.5, 51.5],
            "high": [101.0, 103.0, 51.5, 52.5],
            "low": [98.0, 100.0, 50.0, 51.0],
            "close": [100.0, 102.0, 51.0, 52.0],
            "adjusted_close": [50.0, 51.0, 51.0, 52.0],
            "volume": [1000, 1100, 2400, 2600],
        }
    ).to_parquet(eod / "SPLITCO.parquet", index=False)
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [10.0, 10.5],
            "high": [10.5, 11.0],
            "low": [9.5, 10.0],
            "close": [10.0, 11.0],
            "adjusted_close": [10.0, 11.0],
            "volume": [500, 600],
        }
    ).to_parquet(eod / "PLAIN.parquet", index=False)
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    (lists / "US.json").write_text(
        json.dumps(
            [
                {"Code": "SPLITCO", "Type": "Common Stock"},
                {"Code": "PLAIN", "Type": "Common Stock"},
                {"Code": "SOMEFUND", "Type": "FUND"},
            ]
        )
    )
    (lists / "US_delisted.json").write_text(
        json.dumps([{"Code": "DEADCO", "Type": "Common Stock"}])
    )
    return tmp_path


def test_adjusted_basis_has_no_phantom_split_return(lake: Path) -> None:
    bars = raw_bars("US", "SPLITCO", root=lake)
    assert list(bars.columns) == _COLS
    assert str(bars["ts"].dt.tz) == "UTC"
    rets = bars["close"].pct_change().dropna()
    assert rets.abs().max() < 0.03, f"phantom split return leaked: {rets.tolist()}"
    # O/H/L are rescaled onto the same basis: high stays >= close on every bar
    assert (bars["high"] >= bars["close"] - 1e-9).all()
    assert bars["close"].tolist() == [50.0, 51.0, 51.0, 52.0]


def test_raw_basis_is_vendor_verbatim(lake: Path) -> None:
    bars = raw_bars("US", "SPLITCO", root=lake, basis="raw")
    assert bars["close"].tolist() == [100.0, 102.0, 51.0, 52.0]


def test_missing_symbol_returns_empty(lake: Path) -> None:
    bars = raw_bars("US", "GHOST", root=lake)
    assert bars.empty and list(bars.columns) == _COLS


def test_share_class_dot_falls_back_to_dash(tmp_path: Path) -> None:
    """Index files write share classes with a dot (BRK.B); EODHD archives them with a
    dash (BRK-B). Querying the dotted ticker must recover the dashed file."""
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [400.0, 401.0],
            "high": [402.0, 403.0],
            "low": [399.0, 400.0],
            "close": [401.0, 402.0],
            "adjusted_close": [401.0, 402.0],
            "volume": [1e6, 1e6],
        }
    ).to_parquet(eod / "BRK-B.parquet", index=False)
    bars = raw_bars("US", "BRK.B", root=tmp_path)  # dotted query -> dashed file
    assert not bars.empty
    assert bars["close"].tolist() == [401.0, 402.0]


def test_universe_filters_types_and_merges_delisted(lake: Path) -> None:
    assert raw_universe("US", root=lake) == ["DEADCO", "PLAIN", "SPLITCO"]
    assert raw_universe("US", root=lake, include_delisted=False) == ["PLAIN", "SPLITCO"]


def test_panels_align_and_skip_missing(lake: Path) -> None:
    panels = raw_ohlcv_panels("US", ["SPLITCO", "PLAIN", "GHOST"], root=lake)
    assert set(panels) == {"open", "high", "low", "close", "volume"}
    close = panels["close"]
    assert list(close.columns) == ["PLAIN", "SPLITCO"]  # GHOST skipped
    assert len(close) == 4  # union calendar
    assert close["PLAIN"].dropna().tolist() == [10.0, 11.0]


def test_raw_adjustment_scale_matches_raw_bars_own_rescale(lake: Path) -> None:
    """qs-spuj §2.2's LOOKUP seam: the exact per-day multiplier ``raw_bars`` already applies to
    open/high/low under ``basis="adjusted"`` must be independently retrievable by (code, day) —
    same numbers, not a parallel derivation."""
    scale = raw_adjustment_scale("US", "SPLITCO", root=lake)
    assert scale.tolist() == pytest.approx([0.5, 0.5, 1.0, 1.0])
    assert str(scale.index.tz) == "UTC"
    # cross-check against raw_bars' own math: raw close * scale == adjusted_close it returns
    raw_basis = raw_bars("US", "SPLITCO", root=lake, basis="raw")
    adjusted = raw_bars("US", "SPLITCO", root=lake, basis="adjusted")
    implied = raw_basis["close"].to_numpy() * scale.to_numpy()
    assert implied.tolist() == pytest.approx(adjusted["close"].to_numpy().tolist())


def test_raw_adjustment_scale_is_flat_one_when_no_vendor_adjustment(lake: Path) -> None:
    scale = raw_adjustment_scale("US", "PLAIN", root=lake)
    assert scale.tolist() == pytest.approx([1.0, 1.0])


def test_raw_adjustment_scale_empty_for_missing_symbol(lake: Path) -> None:
    scale = raw_adjustment_scale("US", "GHOST", root=lake)
    assert scale.empty


def test_str_start_end_window_filters(lake: Path) -> None:
    """A string date window (the common shape in research scripts) filters, without blowing up
    with AttributeError.

    Regression pin: ``start.tzinfo`` used to assume datetime input, and passing "2024-01-03"
    raised AttributeError -- the fornax real-data smoke test died on the first call.
    """
    df = raw_bars("US", "SPLITCO", root=lake, start="2024-01-03", end="2024-01-04")
    assert len(df) == 2
    assert df.ts.min().date().isoformat() == "2024-01-03"
    assert df.ts.max().date().isoformat() == "2024-01-04"
