"""When the production assembly path constructs LiveEngine, it never asks the venue what it holds
(qs-e1nu.1).

Note on the file name: the ticket id is ``qs-e1nu.1``, and the mechanical naming of
``quant.probes.probe_path`` would give ``test_qs_e1nu.1.py`` -- a module name with a dot that
pytest cannot import. Here, following the repo convention, the separator is normalised to an
underscore (``test_qs_e1nu_1.py``); the ticket is type=task, not governed by the bug gate
``test_every_bug_claim_has_a_probe``, so the naming divergence has no side effect.

Claim (rechecked on main @ fa9d6a20 when the ticket was filed):

* ``execution/boot_reconcile.require_aligned_boot`` -- the gate that, after a restart and
  before the first order, pulls the venue's real positions/open orders, reconciles them with the
  local ``TradeDB`` and HALTs on drift -- has **0 production callers**. Only
  ``tests/execution/test_boot_reconcile.py`` and ``test_live_dry_run_e2e.py`` call it by hand.
* ``LiveEngine`` has no boot gate whatsoever: the first line of ``tick()`` already starts
  pushing marks, computing targets and submitting orders. An engine that "never asked the
  venue" and an engine that "has just reconciled" are indistinguishable by type.

The consequence is not ugly bookkeeping: after a process crash and restart, an order the
local ``TradeDB`` believes in flight may long since have filled, and the venue may still have
orphan orders we do not recognise. Continuing to reconcile target weights on top of either
divergence is exactly how a restart ends up doubling a position, or fighting a manual
intervention.

The fix (spec phase 1): the ``BootClearance`` frozen dataclass **can only be minted by
require_aligned_boot()**, and ``LiveEngine`` makes it a required field with no default --
"not reconciled" is from then on not a state that can be constructed.

**Fixed**: ``clearance`` is now a kw-only required field of ``LiveEngine``;
``_run_book_path`` (the persistent book path) goes through the real gate, and pure simulation
drivers use the named exemption ``BootClearance.for_simulated_venue()``. The xfail was removed;
the two below are evergreen regression guards.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.execution import boot_reconcile
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.papertrack import BookSpec, Schedule

AAA = Symbol.parse("us.stock.AAA")


def _spec() -> BookSpec:
    return BookSpec(  # type: ignore[arg-type]
        name="qs_e1nu_1_probe",
        market="us.stock",
        universe=("AAA",),
        target_weights=lambda panel, asof, field: {"AAA": 0.50},
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )


class _GateCounter:
    """Count how many times ``require_aligned_boot`` is called -- swapping **every** module
    attribute already bound to this name, not just the one that defines it. ``from ... import
    require_aligned_boot`` leaves an independent reference on the caller module, and patching
    only ``boot_reconcile`` would miss it, so the probe would still report 0 when the gate is in
    fact called -- an always-red probe is as useless as one that never fires."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def _wrap(self, real: Any) -> Any:
        def counting(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(args)
            return real(*args, **kwargs)

        return counting

    def bound_modules(self) -> list[ModuleType]:
        return [
            mod
            for name, mod in list(sys.modules.items())
            if name.startswith("quant.") and getattr(mod, "require_aligned_boot", None) is not None
        ]


@pytest.fixture
def gate_counter(monkeypatch: pytest.MonkeyPatch) -> Iterator[_GateCounter]:
    counter = _GateCounter()
    real = getattr(boot_reconcile, "require_aligned_boot", None)
    if real is not None:
        for mod in counter.bound_modules():
            monkeypatch.setattr(mod, "require_aligned_boot", counter._wrap(real))
    yield counter


def _run_persisted_book_tick(tmp_path: Path) -> Any:
    """One tick of the production book path -- explicit marks/weights keep it entirely offline
    (no DuckDB/network), but the assembly, risk control, LiveEngine.tick and TradeDB persistence
    are all the production code."""
    from quant.scheduler.flows.daily import _run_book_path

    return _run_book_path(
        _spec(),
        cash=100_000.0,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=tmp_path / "trades.db",
        fill_log_path=tmp_path / "fills.csv",
    )


# --------------------------------------------------------------- claim


def test_the_persisted_book_path_asks_the_venue_before_its_first_order(
    tmp_path: Path, gate_counter: _GateCounter
) -> None:
    """The production assembly path must pass through ``require_aligned_boot`` once.

    What is measured is "after this path runs, how many times was that gate called", not "a
    function exists"."""
    _run_persisted_book_tick(tmp_path)

    assert gate_counter.calls, (
        "qs-e1nu.1: after one tick of the persistent book path, require_aligned_boot was never called -- "
        "the first order after a restart does not ask the venue what it holds"
    )


def test_live_engine_is_unconstructible_without_a_boot_clearance() -> None:
    """ "Not reconciled" must be a state that **cannot be constructed**, not a rule that depends on
    review to catch.
    """
    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])

    with pytest.raises(TypeError):
        LiveEngine(router, RiskManager())  # type: ignore[call-arg]


# --------------------------------------------------------------- positive controls


def test_the_gate_counter_sees_a_direct_call_positive_control(
    tmp_path: Path, gate_counter: _GateCounter
) -> None:
    """Control 1: the detector **really fires**.

    Call the gate once directly through the same patched name as above; the counter must record
    1. Without this, the red above might only be because I patched the wrong module (the second
    reference of ``from ... import``), not because nobody really calls the gate -- a counter
    that always reports 0 looks exactly like an honest red.

    Whether the gate itself raises does not matter here, and **must** not matter: when the
    ticket was filed its signature took a single broker, after the fix it takes a
    ``BrokerRouter``, and this control only measures "did the wrapper see this call". The
    gate's behaviour is pinned by ``tests/execution/test_boot_reconcile.py``.
    """
    import contextlib

    from quant.execution.trade_db import TradeDB

    gate = getattr(boot_reconcile, "require_aligned_boot", None)
    if gate is None:  # pragma: no cover - the gate is gone, the claim itself is void
        pytest.fail(
            "require_aligned_boot no longer exists -- the probe is accusing a seam that does not exist"
        )

    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])
    with contextlib.suppress(Exception):
        gate(router, TradeDB(tmp_path / "probe.db"))

    assert len(gate_counter.calls) == 1


def test_the_persisted_book_path_really_assembles_and_ticks_an_engine_positive_control(
    tmp_path: Path,
) -> None:
    """Control 2, pins the **location**: what the above drives really is a path that assembles a
    LiveEngine and sends orders.

    If ``_run_book_path`` returned early under these inputs (warm-up / empty panel), "the gate
    was not called" would become a tautology -- a probe that never had the ability to answer
    correctly (the lesson of qs-ge8a). Here it is required to actually submit orders, and in
    production the only exit through which orders are submitted is ``LiveEngine.tick``.
    """
    result = _run_persisted_book_tick(tmp_path)

    assert result.ok
    assert result.n_output >= 1, "this path sent no orders -- it did not reach LiveEngine.tick"


def test_a_missing_required_field_really_raises_typeerror_positive_control() -> None:
    """Control 3: the detection method "give one fewer required field and get ``TypeError``" is
    itself valid.

    ``risk`` is already required today, and omitting it must blow up -- proving that when the
    claim above fails, the reason is that ``clearance`` can be omitted, and not that the
    dataclass never errors on a missing field.
    """
    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])

    with pytest.raises(TypeError):
        LiveEngine(router)  # type: ignore[call-arg]
