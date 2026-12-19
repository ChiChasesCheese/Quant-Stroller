"""The live-arming gate must sit at the **construction entry point**, not on a side branch that
is not taken by default (qs-qi6c).

`require_live_armed_venue` is the fail-closed door to real money, and the module docstring of
`ib_node.py` asserts that IB goes through it. It does not: the call sits inside
`build_ib_gateway_config`, and that function is only constructed when `dockerized=True` -- all
three defaults are `False`, because this module deliberately runs its own container.

Repro (not armed, no attestation on disk):

    build_ib_node_config(trading_mode="live", orders_enabled=True, load_ids={"AAPL.IBKR"})
    -> exec_clients ['INTERACTIVE_BROKERS'], port 4001 (**live** port), dockerized_gateway None

The five existing test call sites **all** point at `build_ib_gateway_config` -- what they prove is
"the door nobody walks through is locked". So this file tests the **construction point that every
live path must pass through**.

The value of a fail-closed door is not that the logic is right, but that **the next caller cannot
get around it**. A docstring that asserts a protection that does not exist is more dangerous than
no docstring.
"""

from __future__ import annotations

import pytest

from quant.config import settings
from quant.execution.live_arming import LiveArmingError


@pytest.fixture(autouse=True)
def _unarmed(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    """Not armed, and the attestation dir is empty -- the default state on any dev box / CI."""
    monkeypatch.setenv("LIVE_ARMED", "false")
    monkeypatch.setenv("LIVE_ARMING_DIR", str(tmp_path / "arming"))
    settings.cache_clear()
    yield
    settings.cache_clear()


def test_a_live_node_cannot_be_built_unarmed() -> None:
    """Core contract: when not armed, a node connecting to the live port cannot be constructed."""
    from quant.execution.ib_node import build_ib_node_config

    with pytest.raises(LiveArmingError):
        build_ib_node_config(
            trading_mode="live", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
        )


def test_read_only_live_is_refused_too() -> None:
    """Read-only also connects to the live port (4001). Fail-closed does not let go just because
    "this time we place no orders" -- a read-only session on a live account still reads real
    positions, and the next change only needs to flip orders_enabled to True."""
    from quant.execution.ib_node import build_ib_node_config

    with pytest.raises(LiveArmingError):
        build_ib_node_config(
            trading_mode="live", orders_enabled=False, load_ids=frozenset({"AAPL.IBKR"})
        )


def test_the_gate_does_not_depend_on_the_dockerized_branch() -> None:
    """This pins the **cause** of the bug: the guard cannot take effect only when dockerized=True.

    Without this one, adding the guard to the dockerized branch would also turn the two tests above
    green -- and that is exactly the status quo.
    """
    from quant.execution.ib_node import build_ib_node_config

    for dockerized in (False, True):
        with pytest.raises(LiveArmingError):
            build_ib_node_config(
                trading_mode="live",
                orders_enabled=True,
                dockerized=dockerized,
                load_ids=frozenset({"AAPL.IBKR"}),
            )


def test_paper_is_never_gated() -> None:
    """Paper does not check arming -- otherwise daily dev and CI are paralysed, and a gate people
    route around is no gate."""
    from quant.execution.ib_node import build_ib_node_config

    cfg = build_ib_node_config(
        trading_mode="paper", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
    )
    assert cfg.exec_clients


def test_an_armed_operator_can_still_build_it(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The gate must be able to open -- otherwise it is not a gate, it is a wall."""
    from quant.execution.ib_node import IB_VENUE, build_ib_node_config
    from quant.execution.live_arming import record_sandbox_smoke_venue

    monkeypatch.setenv("LIVE_ARMED", "true")
    settings.cache_clear()
    record_sandbox_smoke_venue(IB_VENUE)

    cfg = build_ib_node_config(
        trading_mode="live", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
    )
    assert cfg.exec_clients
