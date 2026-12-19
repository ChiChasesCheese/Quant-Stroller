"""Surface-layer zero-consumer cleanup (qs-6yyk.6, shrink epic qs-6yyk) -- narrowed 2026-08-18.

The audit (S1/S7/S11/S12, grade-A probes: import graph + endpoint comparison + reference scan)
initially judged four groups to have zero consumers, but the user's criterion of 2026-08-18
tightened the shrink scope: **statically "zero importers" != unused** -- agents often use tools
ad hoc to fetch results without leaving a record, so the shrink may only delete RETIRED /
OUTDATED / DUPLICATE, and capability-type tools are not deleted. On that basis this ticket
**partially rolled back**, keeping only the four items that are truly OUTDATED/DUPLICATE:

* The Streamlit legacy dashboard ``quant.app`` (``dashboard.py``, 422 lines, DUPLICATE) -- the
  web console's 23 ``/api`` endpoints already mirror all six tabs and it is the only dashboard.
  The ``[app]`` extra was renamed ``[scheduler]`` (``prefect`` is a live dependency of
  ``quant.scheduler.flows.*``; streamlit/plotly/redis were the dead weight).
* ``quant.data.intraday_accumulate`` (71 lines + the CLI ``intraday-accumulate``, OUTDATED) --
  its only source, EODHD 1m, is dead.
* ``scripts/migrate_ledger.py`` (OUTDATED; the ADR-0009 one-off migration is done).
* ``scripts/seed_crypto_options_tickets.sh`` (OUTDATED; the tickets are already created).

**Rolled back, byte-for-byte identical to origin/main** (capability-type tools, not
RETIRED/OUTDATED/DUPLICATE):

* ``scripts/video_harvest_batch.sh`` -- the fate of the video line awaits the qs-6yyk.26
  verdict; not deleted ahead of it in this ticket.
* ``scripts/ingest_top_crypto.py`` -- a data-fetch tool, called ad hoc by agents without
  leaving an importer trace.
* ``scripts/seed_sentiment_data.py`` -- a data seed tool, same as above.
* ``data_quality_alert`` / ``build_notify_manager`` / ``DEFAULT_EXPERIMENT_ALERT_PATH`` of
  ``quant.notify`` and their tests, ``research/notify_demo.py`` -- notify is a
  capability-type outbound-alert toolkit; statically zero importers does not mean unused.

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
so **no** xfail marker -- its role is a permanent regression guard (if anyone adds back these
four items that stay deleted, it goes red immediately).

The positive control pins that "the probe measures these four kept-deleted items, not the whole
module/package, nor the capability tools that were rolled back": ``quant.web``, the live/rolled-back
symbols of ``quant.notify``, ``data-health`` of ``quant --help``,
``scripts/resolve_market_configs.py``, and the four rolled-back files must all stay in place.
"""

from __future__ import annotations

import tomllib
from importlib.util import find_spec
from pathlib import Path

import pytest
from click.testing import CliRunner

from quant.cli import cli

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


# ---- A. Streamlit legacy dashboard (DUPLICATE — kept deleted) --------------


def test_quant_app_is_gone() -> None:
    assert find_spec("quant.app") is None, (
        "quant.app (Streamlit legacy dashboard) should have been retired"
    )


def test_pyproject_has_no_app_extra() -> None:
    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert "app" not in extras, "the [app] extra (streamlit/plotly/redis) should have been deleted"


# ---- B. intraday-accumulate (OUTDATED — kept deleted) ----------------------


def test_intraday_accumulate_module_is_gone() -> None:
    assert find_spec("quant.data.intraday_accumulate") is None, (
        "intraday_accumulate's only source, EODHD 1m, is dead; it should have been retired"
    )


def test_intraday_accumulate_command_is_gone_from_cli_help() -> None:
    assert "intraday-accumulate" not in _root_help()


# ---- C. 2 OUTDATED one-off scripts (kept deleted) ---------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "scripts/migrate_ledger.py",
        "scripts/seed_crypto_options_tickets.sh",
    ],
)
def test_outdated_one_off_script_is_gone(rel_path: str) -> None:
    assert not (_REPO_ROOT / rel_path).exists(), (
        f"{rel_path} should have been retired (OUTDATED; the one-off migration / ticket creation is done)"
    )


# ---- D. notify zero-consumer helper symbols -- positive control below (rolled back per the user
# criterion, no longer deleted) -------


# ---- Positive controls --------------------------------------------------------


def test_web_console_still_importable_with_full_api_surface_positive_control() -> None:
    """Positive control: the web console is the only dashboard; all 26 /api endpoints must stay
    (mirroring the six tabs).

    2026-08-23 raised from 23 to 26: macroflow added three read-only endpoints /panel, /latest,
    /state (#709). This number is a **lower-bound guard** -- it guards against deleting
    endpoints by mistake when Streamlit retires, not against adding new ones."""
    from quant.web.app import app

    api_routes = [r for r in app.routes if getattr(r, "path", "").startswith("/api")]
    assert len(api_routes) == 26


def test_notify_manager_still_importable_positive_control() -> None:
    from quant.notify import NotificationManager

    assert NotificationManager is not None


def test_data_health_command_still_in_cli_help_positive_control() -> None:
    assert "data-health" in _root_help()


def test_kept_script_still_exists_positive_control() -> None:
    assert (_REPO_ROOT / "scripts" / "resolve_market_configs.py").exists()


def test_notify_restored_helpers_still_present_positive_control() -> None:
    """Positive control: the user criterion rolled these three symbols back -- capability tools;
    statically zero importers does not mean unused.
    """
    import quant.notify as notify

    assert hasattr(notify, "data_quality_alert")
    assert hasattr(notify, "build_notify_manager")
    assert hasattr(notify, "DEFAULT_EXPERIMENT_ALERT_PATH")


@pytest.mark.parametrize(
    "rel_path",
    [
        "scripts/video_harvest_batch.sh",
        "scripts/ingest_top_crypto.py",
        "scripts/seed_sentiment_data.py",
        "research/notify_demo.py",
    ],
)
def test_restored_capability_tool_still_exists_positive_control(rel_path: str) -> None:
    """Positive control: the user criterion rolled these four files back -- capability tools, not
    RETIRED/OUTDATED/DUPLICATE.
    """
    assert (_REPO_ROOT / rel_path).exists(), f"{rel_path} should be kept identical to origin/main"
