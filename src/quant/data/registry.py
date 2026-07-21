"""Backing lookup for market→source factories, keyed by ``(market_full, mode)``.

Not a second public dispatch API. Bars defaults are installed only by
``quant.data.ingest.register_default_sources`` from yaml ``data.source`` →
``_SOURCE_BUILDERS``. Callers resolve defaults via ``ingest.default_source_for``;
do not self-register adapters into this table."""

from __future__ import annotations

from collections.abc import Callable

_REGISTRY: dict[tuple[str, str], Callable[[], object]] = {}


def register(market_full: str, mode: str, factory: Callable[[], object]) -> None:
    _REGISTRY[(market_full, mode)] = factory


def source_for(market_full: str, mode: str) -> object:
    key = (market_full, mode)
    if key not in _REGISTRY:
        raise KeyError(f"no source registered for {key}")
    return _REGISTRY[key]()


def is_registered(market_full: str, mode: str) -> bool:
    return (market_full, mode) in _REGISTRY


def clear() -> None:
    _REGISTRY.clear()
