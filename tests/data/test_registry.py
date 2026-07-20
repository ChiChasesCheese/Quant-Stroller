from __future__ import annotations

import ast
from pathlib import Path

import pytest

from quant.config import market_config, market_ids
from quant.data import registry

REPO = Path(__file__).resolve().parents[2]
# Production bars defaults populate the registry only through ingest — no second
# self-register track (qs-dzl).
_REGISTRY_REGISTER_ALLOWLIST = frozenset(
    {
        "src/quant/data/ingest.py",
        "src/quant/data/registry.py",
    }
)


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
    from quant.data.sources.raw_src import RawSource

    registry.clear()
    register_default_sources()

    # Config-driven (config/markets/*.yaml `data.source`). Fornax is the single source of
    # truth: us/fx/crypto default to the lake-only source (raises off-host, no vendor fallback).
    assert isinstance(registry.source_for("us.stock", "bars"), RawSource)
    assert isinstance(registry.source_for("fx.spot", "bars"), RawSource)
    assert isinstance(registry.source_for("crypto.spot", "bars"), RawSource)
    # crypto.perp has no lake/EODHD spot series → CCXT; cn → fornax jqdata.
    assert isinstance(registry.source_for("crypto.perp", "bars"), CCXTSource)
    assert isinstance(registry.source_for("cn.stock", "bars"), CNStockSource)


def test_bars_defaults_single_track_via_source_builders() -> None:
    """yaml ``data.source`` → ``_SOURCE_BUILDERS`` → registry(mode=bars) is the only track."""
    from quant.data.ingest import _SOURCE_BUILDERS, register_default_sources

    registry.clear()
    register_default_sources()

    for market in market_ids():
        data_cfg = market_config(market).get("data")
        if not data_cfg or "source" not in data_cfg:
            assert not registry.is_registered(market, "bars")
            continue
        name = data_cfg["source"]
        assert name in _SOURCE_BUILDERS, f"{market}: unknown source {name!r}"
        assert registry.is_registered(market, "bars")
        via_registry = registry.source_for(market, "bars")
        via_builder = _SOURCE_BUILDERS[name](data_cfg)
        assert type(via_registry) is type(via_builder)


def test_only_ingest_registers_into_data_registry() -> None:
    """No parallel self-register API — only ingest may call into the registry from src/."""
    hits: list[str] = []
    root = REPO / "src" / "quant"
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(REPO))
        if rel in _REGISTRY_REGISTER_ALLOWLIST:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in {
                "quant.data.registry",
                "quant.data",
            }:
                for alias in node.names:
                    if alias.name in {"register", "registry"}:
                        hits.append(f"{rel}:{node.lineno}: import {alias.name}")
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "register"
                and isinstance(node.value, ast.Name)
                and node.value.id == "registry"
            ):
                hits.append(f"{rel}:{node.lineno}: registry.register")
    assert hits == [], "second registry track:\n" + "\n".join(hits)
