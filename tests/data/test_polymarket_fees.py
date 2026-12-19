"""Fee rates are data: feeType (vendor fee-table id) -> one-way taker bps, all read from yaml."""

from __future__ import annotations

from quant.data.polymarket.fees import taker_fee_bps


def test_known_fee_type_reads_table() -> None:
    assert taker_fee_bps("sports_fees_v2") == 75.0


def test_geopolitics_is_free() -> None:
    assert taker_fee_bps("geopolitics_fees_v2") == 0.0


def test_unknown_or_missing_falls_back_to_default() -> None:
    assert taker_fee_bps("mystery_fees_v9") == 100.0
    assert taker_fee_bps(None) == 100.0
    assert taker_fee_bps("") == 100.0
