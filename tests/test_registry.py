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
    from quant.data.sources.eodhd_eod_src import EODHDEODSource
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    registry.clear()
    register_default_sources()

    assert isinstance(registry.source_for("us.stock", "bars"), YahooChartSource)
    # crypto.spot bars are unified onto EODHD (the configured paid vendor that also feeds
    # the fornax CC lake); CCXT stays the execution venue + the explicit --exchange opt-in.
    assert isinstance(registry.source_for("crypto.spot", "bars"), EODHDEODSource)
    # crypto.perp has no EODHD spot-priced series, so its data plane stays on CCXT.
    assert isinstance(registry.source_for("crypto.perp", "bars"), CCXTSource)
