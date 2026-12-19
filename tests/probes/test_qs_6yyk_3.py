"""experiment zero-consumer cleanup (qs-6yyk.3, shrink epic qs-6yyk) -- narrowing recheck
(2026-08-18).

User rule (2026-08-18): statically "0 importers" != unused -- agents import tool modules ad
hoc and leave no code trace; the shrink may only delete RETIRED / OUTDATED / DUPLICATE, and
capability modules stay. On that basis the deletions in the original ticket were rechecked:

- ``quant.experiment.alpha_league``: **restored**. Alpha League is a capability module (vault
  correlation matrix -> ensemble/gate_book entry), not abandoned code, even though
  research/scripts currently have zero consumers.
- ``quant.experiment.research_loop`` + the CLI ``research-loop`` group (including
  ``ClickPhaseRunner``): **restored**. The research state machine is a capability; zero
  references from routine/skills/CI do not make it RETIRED/OUTDATED/DUPLICATE.
- ``quant.experiment.tracking`` + ``Settings.tracking_backend``: **restored**. The MLflow/W&B
  sidecar is a thin lazy-import adapter; that the main env does not install it does not mean
  the capability should be deleted.
- ``quant.experiment.xref``: **restored**. ``check_xref`` is an integrity-check capability
  (cross-referencing ledger family names against the ``family_aliases`` registry), not a demo;
  ``family_aliases.registered_alias_pairs`` is restored with it (xref's only consumer).
- CLI ``experiment`` / ``book`` commands: **restored**. The original judgement "demo, not a
  capability" does not hold -- the ``gate`` phase of `research_loop` hangs directly off
  ``quant experiment`` (``DEFAULT_PHASE_CLI["gate"]``), so the two are real consumers of
  research-loop and not a grey area; deleting them would cut the only phase through which
  research_loop can advance automatically (non-HITL).

Conclusion: the deletion of four modules + two toy commands in the original qs-6yyk.3 commit
fails the user rule in every case, and **all are restored**. The only deletions of this ticket
that still stand in #686 are three **module moves** (events/causal_audit/qlib_gate_loop follow
their respective only consumers; not deletions) and two **single-implementation Protocol
take-backs** (DeskProjection/DecayMonitor -> concrete classes); neither changes reachable
capability, and this probe does not cover them.

Probe shape: ``find_spec`` is not None (module level, all four restored) + the ``quant --help``
surface (CLI level: research-loop / experiment / book all back) + ``Settings.model_fields``
(config level: tracking_backend back). The positive control shows the same detection means can
answer "present" for **what should stay** (ledger / family_aliases / probes / scoreboard /
check-ledger-charges / quant_data_cache).
"""

from __future__ import annotations

from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli
from quant.config import Settings

# Restored per the 2026-08-18 user rule: capability modules, not zero-consumer cruft.
_RESTORED_MODULES = (
    "quant.experiment.alpha_league",
    "quant.experiment.research_loop",
    "quant.experiment.tracking",
    "quant.experiment.xref",
)

# Restored: research_loop's gate phase is a real consumer of `experiment`, and `book`
# rides along as the same class of CLI wrapper (both are DEFAULT_PHASE_CLI-adjacent).
_RESTORED_COMMANDS = ("experiment", "book", "research-loop")


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def _root_commands() -> set[str]:
    """The top-level command names listed by ``quant --help`` (the first token of each line of the
    Commands: block).
    """
    text = _root_help()
    block = text.split("Commands:", 1)[1]
    return {
        line.split()[0] for line in block.splitlines() if line.startswith("  ") and line.split()
    }


def test_restored_capability_modules_import() -> None:
    """alpha_league / research_loop / tracking / xref are back — capability, not cruft."""
    assert [m for m in _RESTORED_MODULES if find_spec(m) is None] == []


def test_restored_commands_are_on_the_cli_surface() -> None:
    """experiment / book / research-loop are all back on the root CLI surface."""
    assert set(_RESTORED_COMMANDS) <= _root_commands()


def test_settings_still_carry_tracking_backend() -> None:
    assert "tracking_backend" in Settings.model_fields


def test_experiment_facade_still_exposes_restored_names() -> None:
    """``from quant.experiment import ...`` still surfaces alpha_league / tracking names."""
    import quant.experiment as pkg

    restored = {
        "signal_catalog",
        "feed_ensemble",
        "feed_gate_book",
        "strategy_corr_matrix",
        "emit_tracking",
        "tracking_sink",
        "TrackingSink",
    }
    assert restored <= set(pkg.__all__)
    assert [n for n in restored if not hasattr(pkg, n)] == []


def test_kept_modules_still_import_positive_control() -> None:
    """The same yardstick on what should stay: ledger / family_aliases / probes are all there."""
    for mod in ("quant.experiment.ledger", "quant.experiment.family_aliases", "quant.probes"):
        assert find_spec(mod) is not None, mod


def test_kept_commands_still_on_the_cli_surface_positive_control() -> None:
    """``scoreboard`` / ``check-ledger-charges`` (ADR-0009) are still in the same help."""
    assert {"scoreboard", "check-ledger-charges"} <= _root_commands()


def test_settings_probe_can_see_a_real_field_positive_control() -> None:
    assert "quant_data_cache" in Settings.model_fields
