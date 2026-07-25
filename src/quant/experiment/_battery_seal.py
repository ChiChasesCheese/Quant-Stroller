"""Private mint capability for battery sealed tokens (qs-kuuy.2).

Only :mod:`quant.experiment.battery` may import this module — enforced by the
``protect-battery-seal`` import-linter contract in ``.importlinter``. Symbol-level
reach via ``from quant.experiment.battery import _SEAL`` is separately blocked by
``tests/architecture/test_import_linter_contract.py`` AST grep.
"""

from __future__ import annotations

from typing import Final, final

_SEAL_SENTINEL = object()


@final
class _Seal:
    """Module-private mint capability. The one instance is :data:`_SEAL`.

    See :mod:`quant.experiment.battery` module docstring: CI-strength (import-linter
    + AST guard), not compiler-strength.
    """

    __slots__ = ()

    def __init__(self, _token: object = None) -> None:
        if _token is not _SEAL_SENTINEL:
            raise TypeError(
                "_Seal cannot be instantiated; the single mint capability is "
                "quant.experiment._battery_seal._SEAL"
            )


_SEAL: Final = _Seal(_SEAL_SENTINEL)
