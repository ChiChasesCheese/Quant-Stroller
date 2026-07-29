"""Interactive Brokers node assembly (qs-lve.19).

IBKR is the venue that covers US stocks / options / futures / FX for this book, and unlike
Alpaca it has a *native* Nautilus adapter -- so this path does not go through the BaseBroker
bridge (qs-lve.18). What it does need is to arrive inside the safety discipline the repo
already has, rather than beside it.

Two properties carry the weight here, and neither is about IB:

* **``live`` must pass through the existing arming gate** (:mod:`quant.execution.live_arming`,
  qs-lve.6) -- ``live_armed`` plus a recorded sandbox smoke. A new venue that quietly built its
  own path to real money would defeat a guardrail the rest of the system depends on, and would
  do it invisibly, because nothing else in the codebase would look different.
* **Orders are off unless asked for.** IB's own ``read_only_api`` defaults to blocking order
  submission; keeping that default means a misconfigured node connects and observes rather than
  trades. Fail-closed, per ADR-0008.

Port mapping and credential plumbing are also pinned, but as hygiene -- a wrong port fails
loudly on connect, whereas a missing arming check fails silently and expensively.
"""

from __future__ import annotations

import pytest


def test_paper_is_the_default_and_maps_to_the_paper_gateway_port() -> None:
    """4002 is the paper gateway; 4001 is real money. Defaulting to anything but paper would
    make an omitted argument the most dangerous kind of typo."""
    from quant.execution.ib_node import IB_GATEWAY_PORTS, build_ib_data_config

    assert IB_GATEWAY_PORTS == {"paper": 4002, "live": 4001}
    cfg = build_ib_data_config()
    assert cfg.ibg_port == 4002


def test_orders_are_blocked_unless_explicitly_enabled() -> None:
    """``read_only_api=True`` is IB's own kill switch for order submission. A node built without
    saying "I want to trade" should connect and observe, never trade."""
    from quant.execution.ib_node import build_ib_gateway_config

    assert build_ib_gateway_config().read_only_api is True
    assert build_ib_gateway_config(orders_enabled=True).read_only_api is False


def test_live_without_arming_is_refused_by_the_existing_guardrail() -> None:
    """The property that matters most.

    ``live_arming`` (qs-lve.6) is the repo's fail-closed gate to real money: ``live_armed``
    plus a recorded sandbox smoke. A venue that reached live without passing it would be a
    second, unguarded door -- and an invisible one, since nothing else in the code would look
    different. This asserts IB uses that door, not its own."""
    from quant.config import settings
    from quant.execution.broker_factory import LiveBrokerConfigError
    from quant.execution.ib_node import build_ib_gateway_config

    settings.cache_clear()
    with pytest.raises(LiveBrokerConfigError):
        build_ib_gateway_config(trading_mode="live", orders_enabled=True)


def test_live_arming_is_checked_against_the_ib_venue_specifically(monkeypatch, tmp_path) -> None:
    """Arming is per-venue: a sandbox smoke recorded for Alpaca must not unlock IB. Otherwise
    one venue's attestation silently arms every other."""
    from quant.config import settings
    from quant.execution.broker_factory import LiveBrokerConfigError
    from quant.execution.ib_node import build_ib_gateway_config
    from quant.execution.live_arming import record_sandbox_smoke_venue

    monkeypatch.setenv("LIVE_ARMED", "true")
    monkeypatch.setenv("LIVE_ARMING_DIR", str(tmp_path))
    settings.cache_clear()

    # Alpaca has round-tripped in sandbox; IB has not. Armed + someone else's attestation
    # must still be refused, or one venue's smoke silently arms every other.
    record_sandbox_smoke_venue("alpaca")
    with pytest.raises(LiveBrokerConfigError):
        build_ib_gateway_config(trading_mode="live", orders_enabled=True)

    record_sandbox_smoke_venue("ib")
    cfg = build_ib_gateway_config(trading_mode="live", orders_enabled=True)
    assert cfg.trading_mode == "live"
    settings.cache_clear()


def test_credentials_come_from_the_environment_not_from_arguments() -> None:
    """Credentials passed as arguments end up in tracebacks, logs and process listings. The
    gateway reads ``TWS_USERNAME`` / ``TWS_PASSWORD`` itself; this asserts we never put them in
    the config object where a repr would print them."""
    from quant.execution.ib_node import build_ib_gateway_config

    cfg = build_ib_gateway_config()
    rendered = repr(cfg)
    assert cfg.username is None and cfg.password is None
    assert "Dartmouth" not in rendered  # whatever the password is, it is not in here


def test_account_id_is_discovered_not_guessed() -> None:
    """Nautilus requires ``account_id`` to match the logged-in account exactly. We know the
    username but not the ``DU...`` paper account number, and inventing one would fail at connect
    time with a message about the account rather than about the guess. ``None`` means "ask the
    gateway", which is what ``TWS_ACCOUNT`` / managed-accounts discovery is for."""
    from quant.execution.ib_node import build_ib_exec_config

    assert build_ib_exec_config().account_id is None
    assert build_ib_exec_config(account_id="DU1234567").account_id == "DU1234567"


def test_the_client_key_comes_from_nautilus_not_from_a_hand_written_copy() -> None:
    """A restated constant was wrong on the first attempt (``"InteractiveBrokers"`` vs the
    library's ``"INTERACTIVE_BROKERS"``), and the test that should have caught it asserted
    against the same hand-written value -- self-consistent, and self-consistently wrong. The
    config key, the factory registration and ``IB_VENUE`` must all agree, so this asserts
    against Nautilus's own constant."""
    from nautilus_trader.adapters.interactive_brokers.common import IB

    from quant.execution.ib_node import build_ib_node_config, ib_client_id

    assert ib_client_id() == IB
    cfg = build_ib_node_config()
    assert IB in cfg.data_clients
    assert IB in cfg.exec_clients


def test_max_notional_per_order_defaults_from_load_ids_not_hardcoded(monkeypatch) -> None:
    """qs-9d0t: Nautilus's own RiskEngine is the ONLY absolute per-order notional guard on this
    shell (the repo's RiskManager is not wired into a Nautilus TradingNode). A node built for a
    real universe must come out with that universe capped, without the default having to be
    kept in sync by hand against every book that adds IB coverage."""
    from quant.config import settings
    from quant.execution.ib_node import build_ib_node_config

    monkeypatch.setenv("IB_MAX_NOTIONAL_PER_ORDER_USD", "125000")
    settings.cache_clear()
    try:
        load_ids = frozenset({"AAPL.NASDAQ", "SPY.ARCA"})
        cfg = build_ib_node_config(load_ids=load_ids, orders_enabled=True)
        cap = cfg.risk_engine.max_notional_per_order
        assert cap == {"AAPL.NASDAQ": 125_000, "SPY.ARCA": 125_000}
    finally:
        settings.cache_clear()


def test_max_notional_per_order_covers_the_us_diversified_universe() -> None:
    """The concrete scenario the ticket names: a node built for the us_diversified book (25
    symbols) gets all 25 capped, sourced from the book's own universe -- not a second, easily
    stale copy of the symbol list living in this module."""
    from quant.data.sources.ib_source import instrument_ids_for
    from quant.execution.ib_node import build_ib_node_config
    from quant.papertrack.books import US_DIVERSIFIED_SYMS

    assert len(US_DIVERSIFIED_SYMS) == 25
    ids = frozenset(instrument_ids_for(US_DIVERSIFIED_SYMS))
    cfg = build_ib_node_config(load_ids=ids, orders_enabled=True)
    cap = cfg.risk_engine.max_notional_per_order
    assert set(cap) == ids
    assert all(v > 0 for v in cap.values())


def test_an_explicit_empty_cap_is_refused_the_moment_orders_are_enabled() -> None:
    """Fail-closed, same stance as ``read_only_api`` defaulting off: a config that resolves to
    an empty ``max_notional_per_order`` while armed to submit orders must raise rather than
    silently run with no fat-finger guard -- the failure mode this ticket exists to close."""
    from quant.execution.broker_factory import LiveBrokerConfigError
    from quant.execution.ib_node import build_ib_node_config

    with pytest.raises(LiveBrokerConfigError):
        build_ib_node_config(max_notional_per_order={}, orders_enabled=True)

    # Same thing implicitly: orders_enabled=True with no load_ids has nothing to default from.
    with pytest.raises(LiveBrokerConfigError):
        build_ib_node_config(load_ids=None, orders_enabled=True)


def test_an_empty_cap_is_fine_when_orders_are_not_enabled() -> None:
    """A read-only (observe-only) node has nothing to fat-finger, so an empty cap is not an
    error -- only arming (``orders_enabled=True``) makes the missing guard dangerous."""
    from quant.execution.ib_node import build_ib_node_config

    cfg = build_ib_node_config(max_notional_per_order={}, orders_enabled=False)
    assert cfg.risk_engine.max_notional_per_order == {}


def test_the_gateway_container_is_ours_by_default_not_the_librarys() -> None:
    """Nautilus's DockerizedIBGateway hardcodes the container environment, and the setting that
    decides whether the API port ever opens -- ``EXISTING_SESSION_DETECTED_ACTION`` -- is not
    among the fields it exposes. With another IBKR session live, IBC blocks on a modal dialog
    while reporting itself logged in, so the failure presents as an unexplained "connection
    refused". Defaulting to the library's container would ship that trap."""
    from quant.execution.ib_node import build_ib_data_config, build_ib_exec_config

    assert build_ib_data_config().dockerized_gateway is None
    assert build_ib_exec_config().dockerized_gateway is None
    assert build_ib_data_config(dockerized=True).dockerized_gateway is not None


def test_the_provider_helper_starts_the_client_because_omitting_it_fails_silently() -> None:
    """A source-level guard for a runtime trap that cannot be reproduced hermetically.

    ``wait_until_ready()`` only waits for the socket; ``start()`` launches the request tasks.
    Without ``start()`` every request no-ops: ``load_ids_async`` returns normally, the provider
    holds zero instruments, and nothing raises or logs. There is no assertion that catches that
    without a live gateway, so what is pinned here is that the helper still contains the call --
    enough to make a future "tidy-up" that removes it fail loudly instead of silently."""
    import inspect

    from quant.execution import ib_node

    # Only the body: the docstring names both calls in the opposite order (it explains
    # wait_until_ready first), so checking the whole source would compare prose, not code.
    body = inspect.getsource(ib_node.connect_ib_provider).split('"""')[-1]
    assert "client.start()" in body
    assert body.index("client.start()") < body.index("wait_until_ready")
