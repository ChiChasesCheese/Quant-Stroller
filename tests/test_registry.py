from __future__ import annotations

import pytest

from quant.data import registry


def test_register_and_lookup() -> None:
    registry.clear()
    sentinel = object()
    registry.register("us.stock", "fundamentals", lambda: sentinel)
    assert registry.source_for("us.stock", "fundamentals") is sentinel


def test_unknown_raises() -> None:
    registry.clear()
    with pytest.raises(KeyError):
        registry.source_for("us.stock", "bars")


def test_is_registered() -> None:
    registry.clear()
    assert not registry.is_registered("us.stock", "bars")
    registry.register("us.stock", "bars", object)
    assert registry.is_registered("us.stock", "bars")


def test_register_default_sources_populates_builtin_bars() -> None:
    from quant.data.ingest import register_default_sources
    from quant.data.sources.ccxt_src import CCXTSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.lake_src import LakeSource

    registry.clear()
    register_default_sources()

    # Config-driven (config/markets/*.yaml `data.source`). Fornax is the single source of
    # truth: us/fx/crypto default to the lake-only source (raises off-host, no vendor fallback).
    assert isinstance(registry.source_for("us.stock", "bars"), LakeSource)
    assert isinstance(registry.source_for("fx.spot", "bars"), LakeSource)
    assert isinstance(registry.source_for("crypto.spot", "bars"), LakeSource)
    # crypto.perp has no lake/EODHD spot series → CCXT; cn → fornax jqdata.
    assert isinstance(registry.source_for("crypto.perp", "bars"), CCXTSource)
    assert isinstance(registry.source_for("cn.stock", "bars"), CNStockSource)
