"""Deribit option-chain snapshot contract: payload join, units, fornax gating. No network."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.data.options.deribit_chain import (
    CHAIN_COLUMNS,
    DeribitOptionChainStore,
    parse_chain_snapshot,
    snapshot_path,
    write_chain_snapshot,
)
from quant.data.options.instrument import parse_option_code

TS = datetime(2026, 7, 23, 4, 30, tzinfo=UTC)
_EXPIRY_MS = 1773993600000  # 2026-03-20 08:00 UTC (Deribit settles 08:00)


def _summary() -> list[dict[str, object]]:
    return [
        {
            "instrument_name": "BTC-20MAR26-100000-C",
            "bid_price": 0.012,
            "ask_price": 0.014,
            "mid_price": 0.013,
            "mark_price": 0.0131,
            "mark_iv": 54.13,
            "underlying_price": 65408.78,
            "underlying_index": "btc_usd",
            "open_interest": 1461.6,
            "volume": 95.3,
            "volume_usd": 62000.0,
            "interest_rate": 0.0,
        },
        {  # far OTM: venue sends a null bid — must stay NaN, never 0.0
            "instrument_name": "BTC-20MAR26-250000-C",
            "bid_price": None,
            "ask_price": 0.0002,
            "mark_price": 0.00011,
            "mark_iv": 78.2,
            "underlying_price": 65408.78,
            "underlying_index": "btc_usd",
            "open_interest": 12.0,
            "volume": 0.0,
        },
        {"instrument_name": "BTC-NOT-LISTED-C", "bid_price": 1.0},  # no metadata -> dropped
    ]


def _instruments() -> list[dict[str, object]]:
    return [
        {
            "instrument_name": "BTC-20MAR26-100000-C",
            "option_type": "call",
            "strike": 100000.0,
            "expiration_timestamp": _EXPIRY_MS,
            "contract_size": 1.0,
            "tick_size": 0.0005,
        },
        {
            "instrument_name": "BTC-20MAR26-250000-C",
            "option_type": "call",
            "strike": 250000.0,
            "expiration_timestamp": _EXPIRY_MS,
            "contract_size": 1.0,
            "tick_size": 0.0005,
        },
        {  # listed but no summary row -> dropped (nothing to record)
            "instrument_name": "BTC-20MAR26-90000-P",
            "option_type": "put",
            "strike": 90000.0,
            "expiration_timestamp": _EXPIRY_MS,
        },
    ]


def _snap() -> pd.DataFrame:
    return parse_chain_snapshot(_summary(), _instruments(), currency="BTC", ts=TS)


def test_canonical_columns_and_join() -> None:
    df = _snap()
    assert list(df.columns) == CHAIN_COLUMNS
    # only the two contracts present in BOTH payloads survive
    assert set(df["instrument"]) == {"BTC-20MAR26-100000-C", "BTC-20MAR26-250000-C"}


def test_metadata_comes_from_instruments_payload() -> None:
    row = _snap().set_index("instrument").loc["BTC-20MAR26-100000-C"]
    assert row["right"] == "C"
    assert row["strike"] == 100000.0
    assert row["expiry"] == pd.Timestamp("2026-03-20 08:00", tz="UTC")
    assert row["contract_size"] == 1.0


def test_null_bid_is_nan_not_zero() -> None:
    row = _snap().set_index("instrument").loc["BTC-20MAR26-250000-C"]
    assert pd.isna(row["bid"])  # absent quote, NOT a zero bid
    assert row["ask"] == 0.0002


def test_mark_iv_kept_vendor_verbatim_in_percent() -> None:
    # raw is verbatim: 54.13 means 54.13% annualized, NOT 0.5413 — conversion is on read
    row = _snap().set_index("instrument").loc["BTC-20MAR26-100000-C"]
    assert row["mark_iv"] == pytest.approx(54.13)


def test_instrument_name_agrees_with_the_option_code_parser() -> None:
    # ties the qs-cob0 parser (#477) to the chain: venue metadata and the name must agree,
    # so a venue naming change surfaces as a test failure, not silent bad strikes.
    for _, row in _snap().iterrows():
        parsed = parse_option_code(str(row["instrument"]))
        assert parsed.strike == row["strike"]
        assert parsed.right == row["right"]
        assert parsed.expiry == pd.Timestamp(row["expiry"]).date()


def test_empty_payloads_give_empty_canonical_frame() -> None:
    df = parse_chain_snapshot([], [], currency="BTC", ts=TS)
    assert df.empty
    assert list(df.columns) == CHAIN_COLUMNS


def test_non_option_rows_dropped() -> None:
    df = parse_chain_snapshot(
        [{"instrument_name": "BTC-PERPETUAL", "bid_price": 1.0}],
        [{"instrument_name": "BTC-PERPETUAL", "option_type": "", "strike": 0}],
        currency="BTC",
        ts=TS,
    )
    assert df.empty


def test_snapshot_path_layout(tmp_path: object) -> None:
    p = snapshot_path("btc", TS, root=tmp_path)  # type: ignore[arg-type]
    assert p.parts[-4:] == ("deribit_options", "BTC", "2026-07-23", "043000.parquet")


def test_write_then_read_round_trip(tmp_path: object) -> None:
    store = DeribitOptionChainStore(tmp_path)  # type: ignore[arg-type]
    assert not store.available("BTC")  # nothing accumulated yet

    path = write_chain_snapshot(_snap(), currency="BTC", root=tmp_path)  # type: ignore[arg-type]
    assert path is not None and path.exists()

    assert store.available("BTC")
    assert store.days("BTC") == ["2026-07-23"]
    back = store.read_day("BTC", "2026-07-23")
    assert len(back) == 2
    assert list(back.columns) == CHAIN_COLUMNS
    cov = store.coverage("BTC")
    assert cov["days"] == 1 and cov["first"] == "2026-07-23"


def test_empty_snapshot_is_never_written(tmp_path: object) -> None:
    empty = parse_chain_snapshot([], [], currency="BTC", ts=TS)
    assert write_chain_snapshot(empty, currency="BTC", root=tmp_path) is None  # type: ignore[arg-type]


def test_store_degrades_off_host(tmp_path: object) -> None:
    # off-fornax the vendor dir is absent: empty frame, never a raise
    store = DeribitOptionChainStore(tmp_path)  # type: ignore[arg-type]
    assert store.read_day("BTC", "2026-07-23").empty
    assert store.days("BTC") == []
    assert store.coverage("BTC")["days"] == 0
