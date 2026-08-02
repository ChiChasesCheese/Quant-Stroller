"""HistData quote source + quote-driven bars (qs-m8ez) — hermetic, no network.

The vendor-format assertions are the point: HistData stamps US/Eastern *with DST and no tz
marker*, which is the single most common way this dataset gets silently corrupted (an
off-by-one-hour bar index that no downstream check can detect)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.data.tick.base import LOB_COLS, TICK_COLS
from quant.data.tick.histdata import (
    HistDataQuoteSource,
    pair_code,
    parse_m1_csv,
    parse_tick_csv,
)
from quant.data.tick.quotes import (
    QUOTE_BAR_COLS,
    measured_spread_bps,
    quote_bars,
    spread_bps,
)

# Two rows a second apart, then one a minute later — enough to exercise bucketing.
_TICK_CSV = (
    "20240102 090000123,1.09450,1.09460,0\n"
    "20240102 090001456,1.09455,1.09465,0\n"
    "20240102 090100789,1.09470,1.09490,0\n"
)
_M1_CSV = (
    "20240102 090000;1.09450;1.09480;1.09440;1.09470;0\n"
    "20240102 090100;1.09470;1.09500;1.09465;1.09495;0\n"
)


def test_parse_tick_csv_shape_and_dtypes() -> None:
    lob = parse_tick_csv(_TICK_CSV)
    assert list(lob.columns) == LOB_COLS
    assert len(lob) == 3
    assert lob["ts"].dt.tz is not None
    assert lob["ts"].is_monotonic_increasing
    # Sizes are NOT published. A zero would read as "no liquidity" — a different, false claim.
    assert lob["bid_sz"].isna().all()
    assert lob["ask_sz"].isna().all()


def test_tick_timestamps_are_us_eastern_with_dst() -> None:
    """January 09:00 New York = 14:00 UTC (EST, -5); July 09:00 = 13:00 UTC (EDT, -4).

    If this test ever passes with both at the same UTC hour, the vendor timestamps are being
    read as UTC and every bar in the archive is an hour off."""
    winter = parse_tick_csv("20240102 090000000,1.0,1.1,0\n")
    summer = parse_tick_csv("20240702 090000000,1.0,1.1,0\n")
    assert winter["ts"].iloc[0] == pd.Timestamp("2024-01-02 14:00:00", tz="UTC")
    assert summer["ts"].iloc[0] == pd.Timestamp("2024-07-02 13:00:00", tz="UTC")


def test_m1_bars_are_close_stamped() -> None:
    """Vendor stamps the bar's open; this repo's bar time is its close, ``(start, end]``."""
    bars = parse_m1_csv(_M1_CSV)
    assert bars["ts"].iloc[0] == pd.Timestamp("2024-01-02 14:01:00", tz="UTC")
    assert (bars["volume"] == 0.0).all()  # vendor volume is identically 0 — never faked


def test_parse_empty_is_empty_not_error() -> None:
    assert parse_tick_csv("").empty
    assert parse_m1_csv("").empty


@pytest.mark.parametrize(
    ("given", "expected"),
    [("fx.spot.EURUSD", "EURUSD"), ("eur/usd", "EURUSD"), ("USD_JPY", "USDJPY")],
)
def test_pair_code(given: str, expected: str) -> None:
    assert pair_code(given) == expected


def test_pair_code_rejects_non_fx() -> None:
    with pytest.raises(ValueError, match="not an FX pair"):
        pair_code("us.stock.AAPL")


def test_source_is_never_sot_and_is_cache_first(tmp_path) -> None:
    """Without ``allow_download`` the source must be inert — a research run has to be
    replayable from disk, never dependent on a vendor being up."""
    src = HistDataQuoteSource(tmp_path, allow_download=False)
    assert src.is_sot is False
    frame = src.load_month("EURUSD", "tick", 2024, 1)
    assert frame.empty


def test_source_reads_cached_month(tmp_path) -> None:
    path = tmp_path / "EURUSD" / "tick" / "2024-01.parquet"
    path.parent.mkdir(parents=True)
    parse_tick_csv(_TICK_CSV).to_parquet(path, index=False)
    src = HistDataQuoteSource(tmp_path)
    lob = src.fetch_lob(
        "fx.spot.EURUSD",  # type: ignore[arg-type]
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 2, 1, tzinfo=UTC),
    )
    assert len(lob) == 3
    assert list(lob.columns) == LOB_COLS

    ticks = src.fetch_ticks(
        "fx.spot.EURUSD",  # type: ignore[arg-type]
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 2, 1, tzinfo=UTC),
    )
    assert list(ticks.columns) == TICK_COLS
    # Mid prints, explicitly NOT trades: no size, unknown aggressor.
    assert (ticks["size"] == 0.0).all()
    assert (ticks["side"] == "U").all()


# ----------------------------------------------------------------- quote bars


def test_spread_bps_is_relative_to_mid() -> None:
    lob = parse_tick_csv("20240102 090000000,1.0000,1.0002,0\n")
    assert spread_bps(lob).iloc[0] == pytest.approx(0.0002 / 1.0001 * 1e4, rel=1e-9)


def test_spread_bps_drops_crossed_quotes() -> None:
    """A crossed book is a feed defect, not a negative cost. Dropping (not clipping) makes it
    show up as missing coverage instead of a suspiciously cheap regime."""
    lob = parse_tick_csv("20240102 090000000,1.1000,1.0000,0\n")
    assert spread_bps(lob).isna().all()


def test_quote_bars_are_close_stamped_with_measured_spread() -> None:
    lob = parse_tick_csv(_TICK_CSV)
    bars = quote_bars(lob, "1min", drop_partial=False)
    assert list(bars.columns) == QUOTE_BAR_COLS
    # First bucket holds the two 09:00 ticks; stamped at the bucket's CLOSE.
    assert bars["ts"].iloc[0] == pd.Timestamp("2024-01-02 14:01:00", tz="UTC")
    assert bars["n_quotes"].iloc[0] == 2
    assert bars["open"].iloc[0] == pytest.approx((1.09450 + 1.09460) / 2)
    assert bars["close"].iloc[0] == pytest.approx((1.09455 + 1.09465) / 2)
    assert bars["spread_bps_median"].iloc[0] > 0
    # An L1 stream has no traded size — the column exists only for schema identity.
    assert (bars["volume"] == 0.0).all()


def test_quote_bars_price_side_selects_what_you_would_pay() -> None:
    lob = parse_tick_csv(_TICK_CSV)
    mid = quote_bars(lob, "1min", drop_partial=False)
    bid = quote_bars(lob, "1min", drop_partial=False, price="bid")
    ask = quote_bars(lob, "1min", drop_partial=False, price="ask")
    assert bid["close"].iloc[0] < mid["close"].iloc[0] < ask["close"].iloc[0]


def test_quote_bars_never_fabricate_empty_intervals() -> None:
    """No synthetic bars: fabricating flat rows for untraded intervals is exactly how the
    EODHD archive grew the stale prints that break its autocorrelation structure."""
    lob = parse_tick_csv("20240102 090000000,1.0,1.0002,0\n20240102 100000000,1.0,1.0002,0\n")
    bars = quote_bars(lob, "1min", drop_partial=False)
    assert len(bars) == 2  # not 61


def test_quote_bars_drop_partial_withholds_a_forming_bucket() -> None:
    lob = parse_tick_csv("20240102 090010000,1.0,1.0002,0\n")
    assert quote_bars(lob, "1min", drop_partial=True).empty
    assert len(quote_bars(lob, "1min", drop_partial=False)) == 1


def test_quote_bars_empty_input_keeps_schema() -> None:
    out = quote_bars(parse_tick_csv(""))
    assert out.empty
    assert list(out.columns) == QUOTE_BAR_COLS


def test_measured_spread_by_hour() -> None:
    """Hour-of-day is the grouping that matters for FX: a strategy trading at a fixed clock
    time must be costed at that hour's spread, not the day's average."""
    lob = parse_tick_csv(
        "20240102 090000000,1.0000,1.0002,0\n"  # 14:00 UTC, 2 bps
        "20240102 190000000,1.0000,1.0020,0\n"  # 00:00 UTC next day, 20 bps
    )
    out = measured_spread_bps(lob, by="hour")
    assert set(out["group"]) == {14, 0}
    wide = out.set_index("group")["median_bps"]
    assert wide.loc[0] > 5 * wide.loc[14]


# ------------------------------------------------- vendor column-order defect (qs-m8ez)

# HistData's 2007 EURUSD tick files write ask BEFORE bid — 100.0% of 156,836 rows.
_SWAPPED_CSV = "".join(
    f"20070102 09{i:02d}00000,1.323700,1.323200,0\n" for i in range(60)
) + "".join(f"20070102 10{i:02d}00000,1.323600,1.323100,0\n" for i in range(60))


def test_swapped_price_columns_are_detected_and_normalized() -> None:
    """A wholly-inverted file must not be read as 'every quote is a bad tick'.

    Dropped-as-defect is the right response to a handful of crossed prints and the wrong
    response to a file-wide column swap: it leaves the OHLC perfectly usable while silently
    deleting every spread, so nothing downstream ever complains."""
    lob = parse_tick_csv(_SWAPPED_CSV)
    assert lob.attrs["columns_swapped"] is True
    assert (lob["ask_px"] > lob["bid_px"]).all()
    assert spread_bps(lob).notna().all()
    assert spread_bps(lob).median() == pytest.approx(0.0005 / 1.32345 * 1e4, rel=1e-3)


def test_correctly_ordered_files_are_left_alone() -> None:
    lob = parse_tick_csv(
        "".join(f"20170102 09{i:02d}00000,1.05155,1.05181,0\n" for i in range(120))
    )
    assert lob.attrs["columns_swapped"] is False
    assert (lob["ask_px"] > lob["bid_px"]).all()


def test_a_few_crossed_ticks_are_still_treated_as_defects() -> None:
    """Below the detection threshold nothing is swapped — those really are bad ticks."""
    rows = [f"20170102 09{i:02d}00000,1.05155,1.05181,0\n" for i in range(120)]
    rows[5] = "20170102 090500000,1.06000,1.05000,0\n"  # one genuine crossed print
    lob = parse_tick_csv("".join(rows))
    assert lob.attrs["columns_swapped"] is False
    assert spread_bps(lob).isna().sum() == 1


def test_quote_bars_report_the_crossed_rate() -> None:
    """Prices fine + cost silently NaN is the failure mode; the rate makes it countable."""
    rows = [f"20170102 09{i:02d}00000,1.05155,1.05181,0\n" for i in range(4)]
    rows[0] = "20170102 090000000,1.06000,1.05000,0\n"
    bars = quote_bars(parse_tick_csv("".join(rows)), "1h", drop_partial=False)
    assert "crossed_share" in bars.columns
    assert bars["crossed_share"].iloc[0] == pytest.approx(0.25)
