"""instrument_spec — config/markets/*.yaml is the single source of truth for tick/lot/fee."""

from __future__ import annotations

from quant.core.instruments import instrument_spec


def test_instrument_spec_reads_cn_stock_yaml() -> None:
    s = instrument_spec("cn.stock")
    assert s.tick_size == 0.01
    assert s.lot_size == 100.0  # A-share board lot is 100 shares
    assert s.fee_bps == 2.5  # commission_bps from the yaml fees block


def test_instrument_spec_per_market_fees_and_lots() -> None:
    us = instrument_spec("us.stock")
    assert us.lot_size == 1.0
    assert us.fee_bps == 0.0  # commission-free (no taker/commission bps in the yaml)
    cr = instrument_spec("crypto.spot")
    assert cr.fee_bps == 10.0  # taker_bps
    assert cr.lot_size == 0.0  # fractional
    fx = instrument_spec("fx.spot")
    assert fx.fee_bps == 2.0  # taker_bps
    assert fx.tick_size == 0.0001  # 1 pip
