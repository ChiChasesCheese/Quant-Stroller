"""Every name a package advertises in ``__all__`` must actually resolve.

This is the cheap guard against a defect class that only appears when many PRs land
in parallel: a PR adds a symbol to a package's ``__all__`` but forgets the matching
``from quant.<pkg>.<mod> import ...`` line. Nothing in the suite catches it, because
call sites and tests import from the *submodule* (``quant.portfolio.sizing``), never
through the package front door — so the broken promise sits there silently until a
user follows the documented import path and gets ``AttributeError``.

Found exactly that way on 2026-07-21: ``quant.portfolio.__all__`` listed
``LotAllocation`` with no import (PR #442's lot-aware sizing), and ``lot_allocate``
was unexported entirely.

Also pins the inverse for ``import *`` correctness: no ``__all__`` entry may be
duplicated, since a duplicate silently masks a missing sibling during review.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import quant

_PACKAGES = sorted(
    mod.name for mod in pkgutil.walk_packages(quant.__path__, prefix="quant.") if mod.ispkg
)


def test_package_discovery_is_not_empty() -> None:
    # guards the guard: a broken walk would make every test below vacuously pass
    assert len(_PACKAGES) > 5, _PACKAGES
    assert "quant.portfolio" in _PACKAGES


@pytest.mark.parametrize("name", ["quant", *_PACKAGES])
def test_every_all_entry_resolves(name: str) -> None:
    try:
        module = importlib.import_module(name)
    except ImportError as exc:  # optional-extra packages (nautilus, web, ...)
        pytest.skip(f"{name} needs an uninstalled extra: {exc}")

    exported = getattr(module, "__all__", None)
    if not exported:
        return

    missing = [entry for entry in exported if not hasattr(module, entry)]
    assert not missing, (
        f"{name}.__all__ advertises {missing} but the module has no such attribute — "
        f"add the matching `from {name}.<submodule> import ...` line"
    )


@pytest.mark.parametrize("name", ["quant", *_PACKAGES])
def test_all_has_no_duplicates(name: str) -> None:
    try:
        module = importlib.import_module(name)
    except ImportError as exc:
        pytest.skip(f"{name} needs an uninstalled extra: {exc}")

    exported = getattr(module, "__all__", None)
    if not exported:
        return

    seen: set[str] = set()
    dupes = sorted({e for e in exported if e in seen or seen.add(e)})  # type: ignore[func-returns-value]
    assert not dupes, f"{name}.__all__ lists {dupes} more than once"
