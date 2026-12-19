"""scheduler shrink: delete the triage flow + fold the Prefect 1:1 wrappers (jungle/alpha_queue)
+ remove the sma_demo non-production path from daily.py (qs-6yyk.5, shrink epic qs-6yyk).

Evidence (E9/E10 audit):

* ``scheduler/flows/triage.py`` (``triage_flow`` @flow) has 0 production consumers -- its only
  user is its own test; the ``quant triage-run`` CLI command has always called
  ``run_triage_agent`` directly and never went through this wrapper.
* ``scheduler/flows/alpha_queue.py`` (``alpha_queue_flow``) is a 1:1 ``@flow`` wrapper of
  ``run_queue``, whose only caller is ``research/alpha_queue_run.py --prefect`` -- now
  ``--prefect`` is a no-op alias and the script always calls ``run_queue`` directly.
* ``scheduler/flows/jungle_autoloop.py`` (``jungle_autoloop_flow``) is a second-layer Prefect
  wrapper of ``quant.experiment.jungle_autoloop.run_autoloop``, and ``quant jungle-autoloop``
  is a third-layer click wrapper -- folded into a CLI that calls ``run_autoloop`` directly; the
  provider assembly logic (``default_providers``) moves into the library
  (``quant.experiment.jungle_autoloop``), and the CLI keeps only argument validation + output
  formatting.
* The SMA-crossover demo path in ``daily.py`` self-labelled ``NON-PROD`` (``generate_signals`` /
  ``signals_to_target_weights`` / ``demo_broker`` / ``place_paper_orders`` / the
  ``sma_demo=True`` branch / the ``if __name__ == "__main__":`` demo entry) is deleted in full
  -- the only production consumers are ``papertrack.track`` (goes straight to ``LiveEngine``)
  and ``daily_flow(book=BookSpec(...))``. ``flow_risk_manager`` is the exception that stays: it
  is the reference baseline of the permanent regression guard ``tests/probes/test_qs_t435.py``,
  not part of the trading path.

This is a wrap-up probe, not a bug probe: red then green within the same PR, no xfail -- its
role is a permanent regression guard (if anyone adds these Prefect 1:1 wrappers or the demo
path back, it goes red immediately).
"""

from __future__ import annotations

import inspect
from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def test_triage_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.triage") is None, (
        "triage_flow should have been retired (0 production consumers; quant triage-run always called run_triage_agent directly)"
    )


def test_alpha_queue_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.alpha_queue") is None, (
        "alpha_queue_flow should have been retired (a 1:1 Prefect wrapper of run_queue; its only caller now calls it directly)"
    )


def test_jungle_autoloop_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.jungle_autoloop") is None, (
        "jungle_autoloop_flow should have been retired (a second-layer Prefect wrapper of run_autoloop; the CLI now calls the library directly)"
    )


def test_daily_flow_has_no_sma_demo_parameter() -> None:
    from quant.scheduler.flows.daily import daily_flow

    params = inspect.signature(daily_flow).parameters
    assert "sma_demo" not in params, (
        "the NON-PROD branch with sma_demo=True should have been deleted in full"
    )


def test_daily_module_has_no_demo_helpers() -> None:
    import quant.scheduler.flows.daily as daily

    for name in (
        "demo_broker",
        "generate_signals",
        "signals_to_target_weights",
        "place_paper_orders",
    ):
        assert not hasattr(daily, name), (
            f"{name} is a retired NON-PROD demo path and should be gone"
        )


def test_default_eodhd_yahoo_fetcher_is_gone() -> None:
    """The EODHD key has been 401 across the board since 2026-07-31 (qs-08h7); the production
    consumer (daily patrol) now goes through ``quant.data.ingest.default_source_for`` instead of a
    hard-coded dead vendor."""
    import quant.scheduler.flows.daily as daily

    assert not hasattr(daily, "default_eodhd_yahoo_fetcher")


# ---------------------------------------------------------- positive controls


def test_daily_flow_module_and_production_entries_still_importable_positive_control() -> None:
    from quant.scheduler.flows.daily import daily_flow, rebalance_book

    assert callable(daily_flow)
    assert callable(rebalance_book)


def test_jungle_autoloop_cli_still_listed_positive_control() -> None:
    assert "jungle-autoloop" in _root_help()


def test_triage_run_cli_still_listed_positive_control() -> None:
    """triage-run is the real production entry (calls run_triage_agent directly) and has nothing to
    do with the retired triage_flow.
    """
    assert "triage-run" in _root_help()


def test_run_autoloop_still_importable_positive_control() -> None:
    from quant.experiment.jungle_autoloop import run_autoloop

    assert callable(run_autoloop)


def test_run_queue_still_importable_positive_control() -> None:
    from quant.experiment.alpha_queue import run_queue

    assert callable(run_queue)


def test_flow_risk_manager_kept_for_the_qs_t435_regression_guard_positive_control() -> None:
    """Not an oversight: ``flow_risk_manager`` no longer has a trading-path caller, but
    ``tests/probes/test_qs_t435.py`` uses it as the reference baseline, and deleting it would
    quietly lose that regression guard."""
    from quant.scheduler.flows.daily import flow_risk_manager

    assert callable(flow_risk_manager)
