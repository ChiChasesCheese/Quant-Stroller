"""``quant.execution``'s CLI surface — the kill switch (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

import sys

import click


@click.command("kill")
@click.option(
    "--flatten",
    "flatten",
    is_flag=True,
    help="Also close every position (reduce-only MARKET orders) after canceling open "
    "orders. Default is cancel-only.",
)
@click.option(
    "--yes",
    "confirmed",
    is_flag=True,
    help="Required together with --flatten: explicit confirmation for a real position close.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit a machine-readable JSON report")
@click.option(
    "--trade-db-path",
    "trade_db_path",
    default=None,
    type=click.Path(dir_okay=False),
    help="Journal --flatten's closing orders to this TradeDB sqlite file under "
    "book='kill' (qs-offm), so a kill-triggered fill shows up in the same audit "
    "trail as a book's normal orders instead of only in this command's own log. "
    "Optional; cancel-only mode ignores it (cancel creates no new order to journal).",
)
def kill(flatten: bool, confirmed: bool, as_json: bool, trade_db_path: str | None) -> None:
    """Kill switch: cancel every open order (and, with --flatten, close every position)
    on every configured broker — an entry point independent of Prefect/daily_flow/
    LiveEngine, so a jammed scheduler process cannot make this command unable to run
    (qs-nl2f, closing qs-p8js Q1/Q2).

    \b
    Scope and honest limits:
    - This is a python-level loop over BrokerRouter.cancel_all()/flatten_all() —
      best-effort PER BROKER, not an atomic cross-venue transaction: one broker
      erroring never stops the sweep on the others, and every per-order failure is
      reported, never silently swallowed.
    - NOT a true out-of-band channel: it shares the same network/API keys a stuck
      scheduler would also be using. Its value is process independence, not network
      independence — a real network partition or revoked key needs an exchange-side
      manual runbook, not another in-process "second connection" (that was evaluated
      and deliberately rejected — see qs-p8js's notes).
    - The Nautilus TradingNode/IBKR shell (execution/ib_node.py) is a SEPARATE
      process/message-bus and is never reachable from here — always reported below
      as an uncovered venue rather than silently treated as swept.
    - --flatten's closing MARKET orders bypass RiskManager.check / LiveEngine
      entirely and submit straight to each broker: exit paths stay open through
      REDUCING and HALTED alike (qs-cyre / PR #591) — a kill switch must never be
      blocked by the very gates it exists to escape.
    """
    if flatten and not confirmed:
        raise click.ClickException(
            "--flatten closes real positions with MARKET orders — pass --yes to confirm"
        )

    from quant.execution.broker_factory import UNCOVERED_KILL_VENUES, build_kill_router

    router = build_kill_router()
    if flatten:
        trade_db = None
        if trade_db_path is not None:
            from quant.execution.trade_db import TradeDB

            trade_db = TradeDB(trade_db_path)
        sweep = router.flatten_all(trade_db=trade_db)
        legs = [("cancel", sweep.cancel), ("flatten", sweep.flatten)]
        ok = sweep.ok
    else:
        cancel_results = router.cancel_all()
        legs = [("cancel", cancel_results)]
        ok = all(r.ok for r in cancel_results)

    if as_json:
        import json as _json

        payload: dict[str, object] = {
            leg_name: [
                {
                    "broker": r.broker,
                    "attempted": r.attempted,
                    "succeeded": r.succeeded,
                    "failed": [{"target": t, "error": e} for t, e in r.failed],
                    "error": r.error,
                    "ok": r.ok,
                }
                for r in results
            ]
            for leg_name, results in legs
        }
        payload["uncovered_venues"] = list(UNCOVERED_KILL_VENUES)
        payload["ok"] = ok
        click.echo(_json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        click.echo(f"quant kill: {'cancel+flatten' if flatten else 'cancel-only'}")
        for leg_name, results in legs:
            click.echo(f"[{leg_name}]")
            for r in results:
                if r.error is not None:
                    click.echo(f"  {r.broker}: ERROR discovering targets — {r.error}")
                    continue
                click.echo(
                    f"  {r.broker}: attempted={r.attempted} "
                    f"succeeded={len(r.succeeded)} failed={len(r.failed)}"
                )
                for target, err in r.failed:
                    click.echo(f"    FAILED {target}: {err}")
        click.echo("uncovered venues (not reachable from this process):")
        for v in UNCOVERED_KILL_VENUES:
            click.echo(f"  - {v}")

    if not ok:
        sys.exit(1)


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(kill)
