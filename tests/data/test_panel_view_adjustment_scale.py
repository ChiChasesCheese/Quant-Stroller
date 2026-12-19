"""End-to-end: panel_view's aggregation post-processing step reusing raw.py's own vendor scale
(qs-spuj §2.2 — the "adjustment seam" panel_view's post-aggregation rescale).

Design: docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md §2.2. qs-v1nr
(#584) already wired panel_view's ``adjustment_scale`` PARAMETER through to the existing
``_rescale_prices`` (the daily path's own qs-yhs1 rescaler) — that test file's own comment says
so explicitly ("deriving a real vendor scale from raw.py is qs-spuj's job"). This file closes
that gap: :func:`quant.data.raw.raw_adjustment_scale` (the table LOOKUP, keyed by (code, trading
day), reusing the exact one-line ``adjusted_close/close`` ratio ``raw_bars`` already computes —
no second derivation) feeds :func:`quant.data.panel.eodhd_adjustment_scale` (the Symbol-keying
bridge) feeds ``panel_view(..., adjustment_scale=...)``.

The end-to-end claim: panel_view fed AS-TRADED bars + the looked-up scale must reproduce
panel_view fed the vendor's ALREADY-ADJUSTED daily bars, bit-for-bit — "the panel built directly
from adjusted daily bars" the acceptance criteria names. This fixture's price history crosses a
real 2:1 split (SPLITCO's scale goes 0.5 -> 1.0 mid-window) — legitimate at DAILY cadence, since
the per-trading-day scale is looked up separately for each day; §2.3's ex-date EXEMPTION only
applies to a decision MOMENT landing intraday on the ex-date itself (no intraday-resolution
adjustment table exists to answer "which factor at 10:30 on split day"), which does not arise
here (a single daily CLOSE moment per day, never intraday). The dedicated ex-date tests
(``tests/data/test_ex_date_window.py``) cover that separate, sub-day axis.
"""

from __future__ import annotations

import datetime as dt
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.panel_view import eodhd_adjustment_scale, panel_view
from quant.data.quality import audit_panels
from quant.data.raw import raw_bars
from quant.strategy.contract import DecisionMoment, SessionAnchor

_UTC = ZoneInfo("UTC")


@pytest.fixture()
def lake(tmp_path: Path) -> Path:
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    # SPLITCO: a real 2:1 split effective between day2 and day3 — raw close halves, adjusted
    # stays smooth (scale: 0.5, 0.5, 1.0, 1.0). Round multipliers -> exact float arithmetic, no
    # rounding-order drift between "close * scale" (panel_view's path) and "adjusted_close read
    # directly" (raw_bars' own path) to fuzz the bit-for-bit assertion below.
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "open": [99.0, 101.0, 50.5, 51.5],
            "high": [101.0, 103.0, 51.5, 52.5],
            "low": [98.0, 100.0, 50.0, 51.0],
            "close": [100.0, 102.0, 51.0, 52.0],
            "adjusted_close": [50.0, 51.0, 51.0, 52.0],
            "volume": [1000.0, 1100.0, 2400.0, 2600.0],
        }
    ).to_parquet(eod / "SPLITCO.parquet", index=False)
    # PLAIN: no vendor adjustment at all (scale == 1.0 throughout) — the crypto/fx-shaped
    # degenerate case, still exercised through the SAME code path (not a special case).
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            "open": [10.0, 10.5, 10.6, 10.7],
            "high": [10.5, 11.0, 11.1, 11.2],
            "low": [9.5, 10.0, 10.1, 10.2],
            "close": [10.0, 11.0, 11.1, 11.2],
            "adjusted_close": [10.0, 11.0, 11.1, 11.2],
            "volume": [500.0, 600.0, 610.0, 620.0],
        }
    ).to_parquet(eod / "PLAIN.parquet", index=False)
    return tmp_path


def _close_moment() -> DecisionMoment:
    return DecisionMoment(anchor=SessionAnchor.CLOSE, field="close", at=dt.time(15, 55), tz=_UTC)


def test_aggregation_post_processing_matches_adjusted_daily_panel_bit_for_bit(lake: Path) -> None:
    codes = ["SPLITCO", "PLAIN"]
    symbols = [Symbol.parse(f"us.stock.{c}") for c in codes]
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 10, tzinfo=UTC)
    fields = ("open", "high", "low", "close", "volume")
    moment = _close_moment()

    # Reference: "the panel built directly from adjusted daily bars" — raw.py's own basis=
    # "adjusted" path, read straight into panel_view with NO adjustment_scale (nothing left to
    # rescale, it is already on the adjusted basis).
    adjusted_bars = {
        sym: raw_bars("US", code, root=lake, start=start, end=end, basis="adjusted")
        for sym, code in zip(symbols, codes, strict=True)
    }
    reference = panel_view(adjusted_bars, (moment,), fields)

    # Test path: AS-TRADED bars (no vendor adjustment applied) + the looked-up scale, exactly
    # the qs-spuj §2.2 aggregation post-processing seam: raw_bars(basis="raw") stands in for a
    # fine-cadence aggregate that produced as-traded coarse OHLC (§2.2's own worked example —
    # IB/tick has no adjusted_close of its own), and eodhd_adjustment_scale is the (code,
    # trading day) LOOKUP against the SAME vendor conversion raw.py already ran.
    raw_bars_map = {
        sym: raw_bars("US", code, root=lake, start=start, end=end, basis="raw")
        for sym, code in zip(symbols, codes, strict=True)
    }
    scale = eodhd_adjustment_scale(symbols, exchange="US", root=lake, start=start, end=end)
    assert set(scale) == set(symbols)  # both codes have an archived vendor scale to look up
    got = panel_view(raw_bars_map, (moment,), fields, adjustment_scale=scale)

    # §2.4's precondition, unwaivable: both panels must clear the basis-consistency gate before
    # they are trusted as comparable at all.
    audit_panels(reference).raise_if_failed()
    audit_panels(got).raise_if_failed()

    for field in fields:
        pd.testing.assert_frame_equal(got[field], reference[field], check_exact=True)


def test_scale_lookup_omits_symbols_with_no_archived_vendor_scale(lake: Path) -> None:
    """A symbol with nothing archived is left out of the lookup result (not silently defaulted
    to an identity scale) — panel_view's own contract (mirrored by eodhd_adjustment_scale's
    docstring) is that an ABSENT symbol in ``adjustment_scale`` is an explicit "no factor known"
    signal, not an assumption."""
    ghost = Symbol.parse("us.stock.GHOST")
    splitco = Symbol.parse("us.stock.SPLITCO")
    scale = eodhd_adjustment_scale([splitco, ghost], exchange="US", root=lake)
    assert splitco in scale
    assert ghost not in scale


def test_no_scale_lookup_needed_for_crypto_fx_identity_case() -> None:
    """§2.3: crypto/fx never call this lookup at all — adjustment_scale=None is the CORRECT
    default (no split/dividend concept), not a degenerate/missing case. Pinned here so this
    file's own claim ("not the right lookup for crypto/fx") stays checked, not just narrated."""
    sym = Symbol.parse("crypto.spot.BTC/USDT")
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    bars = {
        sym: pd.DataFrame(
            {
                "ts": idx,
                "open": [100.0, 101.0, 102.0],
                "high": [101.0, 102.0, 103.0],
                "low": [99.0, 100.0, 101.0],
                "close": [100.5, 101.5, 102.5],
                "volume": [10.0, 11.0, 12.0],
            }
        )
    }
    moment = _close_moment()
    with_none = panel_view(bars, (moment,), ("close",), adjustment_scale=None)
    without_kw = panel_view(bars, (moment,), ("close",))
    pd.testing.assert_frame_equal(with_none["close"], without_kw["close"], check_exact=True)
