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

from typing import Any, Final, final

_SEAL_SENTINEL = object()


@final
class _MintToken:
    """Per-mint witness: the EXACT field values one mint call produced (qs-e1nu.8).

    The seal alone proves "some mint happened"; it says nothing about *what* was minted,
    which is why ``dataclasses.replace`` could carry a genuine seal onto rewritten fields
    and manufacture a clearance that answers ``reconciled is True`` (the known limit
    qs-e1nu.1 wrote down and deferred here). A token records its own mint's values and
    :meth:`authenticates` re-checks them, so a rewritten copy carries a token that no
    longer matches what it is attached to.

    Identity, not equality, for the two things where a look-alike must not pass: the
    ``venue_snapshot`` object and the broker objects behind the router. Two distinct
    ``PaperBroker``s compare equal on every visible attribute (same class, same ``name``)
    — "the same venue" has to mean the same object, and holding the brokers keeps them
    alive so an ``id()``-based fingerprint's reuse hazard never arises.
    """

    __slots__ = ("_brokers", "_cleared_at", "_exemption", "_snapshot", "_venue")

    def __init__(
        self,
        _token: object,
        *,
        venue_snapshot: object,
        cleared_at: object,
        exemption: str,
        venue: str,
        brokers: tuple[Any, ...],
    ) -> None:
        if _token is not _SEAL_SENTINEL:
            raise TypeError("_MintToken cannot be instantiated; mint one via _SEAL.mint_token(...)")
        self._snapshot = venue_snapshot
        self._cleared_at = cleared_at
        self._exemption = exemption
        self._venue = venue
        self._brokers = brokers

    def authenticates(
        self,
        *,
        venue_snapshot: object,
        cleared_at: object,
        exemption: str,
        venue: str,
    ) -> bool:
        """True only if these are the values this token was minted with."""
        return (
            venue_snapshot is self._snapshot
            and cleared_at == self._cleared_at
            and exemption == self._exemption
            and venue == self._venue
        )

    def covers(self, brokers: tuple[Any, ...]) -> bool:
        """True only if ``brokers`` are the very objects that were reconciled."""
        return len(brokers) == len(self._brokers) and all(
            a is b for a, b in zip(brokers, self._brokers, strict=True)
        )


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

    def mint_token(
        self,
        *,
        venue_snapshot: object,
        cleared_at: object,
        exemption: str,
        venue: str,
        brokers: tuple[Any, ...],
    ) -> _MintToken:
        """Mint a :class:`_MintToken` — holding the seal IS the capability to mint one."""
        return _MintToken(
            _SEAL_SENTINEL,
            venue_snapshot=venue_snapshot,
            cleared_at=cleared_at,
            exemption=exemption,
            venue=venue,
            brokers=brokers,
        )


_SEAL: Final = _Seal(_SEAL_SENTINEL)
