"""Declarative source registry keyed by (market_full, mode), replacing the
hardcoded if/else dispatch. Sources self-register so adding a source/mode is one
call, not an edit to a central function."""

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


def clear() -> None:
    _REGISTRY.clear()
