"""instrument_spec — config/markets/*.yaml is the single source of truth for tick/lot/fee."""

from __future__ import annotations

from unittest import mock

from quant.core.instruments import instrument_spec


def test_instrument_spec_reads_cn_stock_yaml() -> None:
    s = instrument_spec("cn.stock")
    assert s.tick_size == 0.01
    assert s.lot_size == 100.0  # A-share board lot is 100 shares
    assert s.fee_bps == 2.5  # taker_bps (= commission_bps) from the yaml fees block
    assert s.maker_bps == 2.5  # no maker rebate on A-shares


def test_instrument_spec_per_market_fees_and_lots() -> None:
    us = instrument_spec("us.stock")
    assert us.lot_size == 1.0
    assert us.fee_bps == 1.0  # standardized taker_bps (~1bp effective half-spread on liquid names)
    assert us.maker_bps == 0.0  # can rest passively at no fee
    cr = instrument_spec("crypto.spot")
    assert cr.fee_bps == 10.0  # taker_bps
    assert cr.maker_bps == 10.0  # maker_bps
    assert cr.lot_size == 0.0  # fractional
    fx = instrument_spec("fx.spot")
    assert fx.fee_bps == 2.0  # taker_bps
    assert fx.tick_size == 0.0001  # 1 pip


def test_instrument_spec_maker_bps_defaults_to_taker() -> None:
    # When a yaml fees block omits maker_bps, the accessor falls back to the taker/fee rate.
    cfg = {"fees": {"taker_bps": 7.0}, "trading": {}}
    with mock.patch("quant.core.instruments.market_config", return_value=cfg):
        spec = instrument_spec("fake.market")
    assert spec.fee_bps == 7.0
    assert spec.maker_bps == 7.0  # fell back to taker_bps
