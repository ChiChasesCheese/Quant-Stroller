"""quant — unified CLI entry point.

Examples:
  quant ingest --symbol us.stock.AAPL --start 2023-01-01
  quant ingest --symbol crypto.spot.BTC/USDT --start 2023-01-01
  quant symbols

This module is a loader, not a command file. Every package that owns commands exposes
``commands.register(cli)`` and this lists them — the same shape as ``quant.web.app``'s
``include_router`` block, and for the same reason: adding a command to a package must not
require editing the shell. Nothing here knows what any command does (qs-e1nu.11).

The registration is deferred until the group is first asked about its commands, so
``import quant.cli`` costs one click import and nothing else. That is load-bearing rather
than cosmetic: ``quant.data``'s front door imports duckdb, so an eager loader would drag
the whole data plane (and pandas, and pyarrow) into every process that merely imports the
CLI. Pinned by ``tests/cli/test_cli_import_is_cheap.py``.
"""

from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any

import click
from loguru import logger

if TYPE_CHECKING:
    from collections.abc import Callable

# One line per package that owns CLI commands. Copied from web/app.py's include_router
# list, including its explicitness: no filesystem scanning, no entry points, no import
# order surprises — the set of participating packages is readable in one screen.
COMMAND_MODULES: tuple[str, ...] = (
    "quant.backtest.commands",
    "quant.data.commands",
    "quant.execution.commands",
    "quant.experiment.commands",
    "quant.factortiming.commands",
    "quant.macroflow.commands",
    "quant.papertrack.commands",
    "quant.reports.commands",
    "quant.scheduler.commands",
    "quant.scout.commands",
)


class RegistryGroup(click.Group):
    """Root group whose subcommands are contributed by each package's ``commands.register``.

    The import happens on the first question click asks about the command set
    (``list_commands`` for ``--help``, ``get_command`` to dispatch), never at module import.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Assigned before super().__init__, which calls add_command -> ... -> _register_all
        # on some click paths; the flag has to exist by then.
        self._registered = False
        super().__init__(*args, **kwargs)

    def _register_all(self) -> None:
        if self._registered:
            return
        # Set before importing: a module that fails to register must surface its own
        # ImportError, not recurse through add_command back into here.
        self._registered = True
        for module_path in COMMAND_MODULES:
            register: Callable[[click.Group], None] = importlib.import_module(module_path).register
            register(self)

    def list_commands(self, ctx: click.Context) -> list[str]:
        self._register_all()
        return super().list_commands(ctx)

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        self._register_all()
        return super().get_command(ctx, cmd_name)


@click.group(cls=RegistryGroup)
@click.option("--log-level", default="INFO", show_default=True)
def cli(log_level: str) -> None:
    logger.remove()
    logger.add(sys.stderr, level=log_level.upper())


def main() -> None:
    cli(standalone_mode=True)


if __name__ == "__main__":
    main()
