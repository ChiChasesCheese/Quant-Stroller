"""Private mint capability for :class:`~quant.execution.boot_reconcile.BootClearance` (qs-e1nu.1).

Only :mod:`quant.execution.boot_reconcile` may import this module — enforced by the
``protect-boot-seal`` import-linter contract in ``.importlinter``. Symbol-level reach
via ``from quant.execution.boot_reconcile import _SEAL`` is separately blocked by the
AST grep in ``tests/architecture/test_import_linter_contract.py``.

Deliberately a copy of the :mod:`quant.experiment._battery_seal` shape rather than a
shared generic ``Seal`` in some ``quant.core`` module: a *shared* mint capability is,
by construction, one importable token that forges tokens for BOTH domains, which is
exactly the property the seal exists to deny. Two tiny sealed modules with two
single-importer contracts is the point, not duplication to be refactored away.
"""

from __future__ import annotations

from typing import Final, final

_SEAL_SENTINEL = object()


@final
class _Seal:
    """Module-private mint capability. The one instance is :data:`_SEAL`.

    CI-strength (import-linter + AST guard), not compiler-strength — see the
    :mod:`quant.execution.boot_reconcile` module docstring for the honest limits.
    """

    __slots__ = ()

    def __init__(self, _token: object = None) -> None:
        if _token is not _SEAL_SENTINEL:
            raise TypeError(
                "_Seal cannot be instantiated; the single mint capability is "
                "quant.execution._boot_seal._SEAL"
            )


_SEAL: Final = _Seal(_SEAL_SENTINEL)
