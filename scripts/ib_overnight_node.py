#!/usr/bin/env python
"""Resident Nautilus TradingNode running the overnight ETF book against IBKR paper.

**This sends real orders** to the paper account. Two things are therefore explicit rather than
default:

* ``--arm`` is required. Building and connecting a node that CAN trade is one decision; letting
  it actually trade is another, and conflating them is how a config typo becomes a position.
  Without it the node runs read-only: it connects, subscribes, logs what it WOULD do, and
  submits nothing.
* **A resident node holds the IBKR session.** One session per username, so while this runs you
  cannot log into the IBKR web or mobile client -- the node will take the session back
  (``EXISTING_SESSION_DETECTED_ACTION=primary``). That is the cost of resident, and it is a
  choice, not a surprise.

**Trades the moments the BOOK declares.** ``quant.strategy.contract.decision_moments`` derives
them from ``overnight_etf_book()``'s ``mark_fields`` crossed with the market's session config,
so this node cannot drift from the track it is supposed to reproduce. Daily bars reach a live
node only AFTER the close, so a bar-driven version would put the entry past its moment and
leave the exit with nothing to fire on; the clock removes that. Sizing prefers the live quote,
falling back to the last close.

Usage::

    scripts/ib_overnight_node.py               # connect + log intentions, submit nothing
    scripts/ib_overnight_node.py --arm         # actually trade the paper account
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
UNIVERSE = ("SPY", "QQQ", "IWM", "DIA")


def _gateway(action: str) -> None:
    subprocess.run([str(REPO / "scripts" / "ib_gateway.sh"), action, "paper"], check=action == "up")


def _wait_until_ib_answers(tries: int = 6) -> None:
    """Do not start the node until IB actually answers a request.

    An open API port is not readiness: IB's back-end farms connect after the socket, and a node
    started in that window fails with ``Couldn't connect to TWS`` -- a message about TWS
    CONFIGURATION for a problem about TIMING, which is exactly as misleading as the
    "Unable to resolve contract details" this project already chased once.

    The probe reuses the native batch path rather than inventing a readiness API: if one real
    request for one symbol comes back, IB is up."""
    from datetime import UTC, datetime, timedelta

    from quant.data.sources.ib_source import fetch_ib_panels

    end = datetime.now(UTC)
    for attempt in range(1, tries + 1):
        try:
            panels = fetch_ib_panels(("SPY",), start=end - timedelta(days=10), end=end)
            if panels.get("close", None) is not None and not panels["close"].empty:
                print(f"IB answering (attempt {attempt})", file=sys.stderr)
                return
        except Exception as exc:
            print(f"  probe {attempt}: {type(exc).__name__}", file=sys.stderr)
        time.sleep(15)
    raise SystemExit("IB never answered a probe request — not starting the node")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", action="store_true", help="submit real orders to the paper account")
    ap.add_argument("--window", type=int, default=40)
    ap.add_argument("--gross", type=float, default=0.95)
    ap.add_argument("--no-gateway", action="store_true")
    args = ap.parse_args()

    from nautilus_trader.adapters.interactive_brokers.common import IB, IB_VENUE
    from nautilus_trader.adapters.interactive_brokers.factories import (
        InteractiveBrokersLiveDataClientFactory,
        InteractiveBrokersLiveExecClientFactory,
    )
    from nautilus_trader.live.node import TradingNode
    from nautilus_trader.model.data import BarType

    from quant.data.sources.ib_source import instrument_ids_for
    from quant.execution.ib_node import build_ib_node_config
    from quant.papertrack.books import certify_book, overnight_etf_book
    from quant.strategy.overnight_etf import build_strategy_class

    # Gateway up and ANSWERING before the node is constructed. `TradingNode.build()` starts its
    # own connect/reconnect loop immediately, so building first means the node spends its
    # retries against a gateway that is not logged through yet and reports "Couldn't connect to
    # TWS" -- a message about TWS CONFIGURATION for a problem about ORDER OF OPERATIONS.
    if not args.no_gateway:
        _gateway("up")
    _wait_until_ib_answers()

    # Certify BEFORE anything else: if this book may not trade, nothing downstream should run.
    _token = certify_book(overnight_etf_book(universe=UNIVERSE))
    print(
        f"book certified: {_token.spec.name} · moments "
        + ", ".join(f"{m.field}@{m.at}" for m in _token.moments),
        file=sys.stderr,
    )

    ids = instrument_ids_for(UNIVERSE)
    bar_types = [BarType.from_str(f"{i}-1-DAY-LAST-EXTERNAL") for i in ids]

    cfg = build_ib_node_config(
        account_id=os.getenv("IB_ACCOUNT_ID"),
        orders_enabled=args.arm,
        load_ids=frozenset(ids),
    )
    node = TradingNode(config=cfg)
    node.add_data_client_factory(IB, InteractiveBrokersLiveDataClientFactory)
    node.add_exec_client_factory(IB, InteractiveBrokersLiveExecClientFactory)
    node.build()

    strategy_cls = build_strategy_class()

    class _Cfg:
        """Minimal config object the strategy reads. Kept local so the strategy module never
        imports Nautilus at module scope."""

        bar_types = tuple(bar_types)
        window = args.window
        gross = args.gross
        venue_obj = IB_VENUE
        # A CERTIFIED book, not a raw spec: certify_book refuses anything unregistered, or
        # frictionless, or whose moments cannot be placed on a clock. The node therefore
        # cannot be handed a book that never passed the contract — it fails to construct,
        # rather than failing a review that may not happen.
        moments = tuple(_token.moments)

    strategy = strategy_cls(_Cfg())
    node.trader.add_strategy(strategy)

    mode = "ARMED — will submit real orders" if args.arm else "READ-ONLY — logs only"
    print(f"overnight_etf node · {mode} · universe {UNIVERSE}", file=sys.stderr)
    print(
        "resident node holds the IBKR session; you cannot log in elsewhere while it runs",
        file=sys.stderr,
    )

    try:
        node.run()
    except KeyboardInterrupt:
        print("shutting down", file=sys.stderr)
    finally:
        node.dispose()
        if not args.no_gateway:
            _gateway("down")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
