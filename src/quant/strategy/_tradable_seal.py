"""Module-private capability for :mod:`quant.strategy.contract`.

Isolated in its own module so the import-linter ``protected`` contract can name it: only
``contract`` may import it, which is what stops a live node from minting its own permission to
trade. Mirrors ``quant.experiment._battery_seal`` (qs-kuuy.2).
"""

from __future__ import annotations


class _Seal:
    """Uninhabited-by-convention capability. Identity is the check, not the type."""

    __slots__ = ()


_SEAL = _Seal()
