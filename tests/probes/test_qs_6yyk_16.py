"""``execution/positions.py`` retired (qs-6yyk.16, shrink epic qs-6yyk).

Evidence (audit T3/T4, PROBED): ``rg 'PositionKeeper\\(|LivePositionMonitor\\('  src`` -> 0
production construction sites, only docstring self-references remain; the only runtime
consumers are its own tests (``tests/execution/test_positions*.py``, 1,116 LOC) and two bug
probes (``tests/probes/test_qs_7hjy.py`` / ``test_qs_9f45.py``) that use ``PositionState.apply``
as the reference implementation for average price / reversal criteria. Position SoT = the
broker ledger + Nautilus ``Position`` (ADR-0010).

The same "weighted average / reduce keeps / reversal marks at fill price" average-price upsert
logic was copied verbatim three times -- ``broker/paper.py``, ``broker/paper_options.py``,
``execution/positions.py`` (qs-9f45's own words: "copied verbatim"). This ticket converges it
into one implementation, ``quant.broker._position_math.apply_fill``; ``paper.py`` /
``paper_options.py`` now call it, then the whole ``execution/positions.py`` + its test file are
deleted, and the reference implementation of the two probes now points at the new helper.

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
**no** xfail marker -- its role is a permanent regression guard (if anyone adds positions.py
back, or copies the average-price upsert logic out into a second implementation again, it goes
red immediately).

The positive control pins that the probe measures "does the module exist" + "the upsert logic
has only one implementation", not a coincidence -- ``quant.execution.boot_reconcile`` (the half
left over from resident reconciliation) is still importable, the two paper brokers are still
importable and still normal implementations of ``BaseBroker``, and the two bug probes are still
green after the change.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_SRC_DIRS = (REPO / "src" / "quant" / "broker", REPO / "src" / "quant" / "execution")


def _weighted_avg_upsert_count() -> int:
    """AST fingerprint: how many times a ``(a*b + c*d) / e`` shaped weighted-average expression
    appears in broker+execution.

    Uses AST shape rather than a literal grep -- the variable names of the three copies are not
    entirely the same (``existing.avg_price``/``existing.qty`` vs ``old_avg``/``old_qty``), and a
    literal match would miss the ``execution/positions.py`` copy and count "three copies" as
    two. The shape match targets the weighted-average formula itself: a ``Div`` whose left side
    is an ``Add`` of two ``Mult``s.
    """
    count = 0
    for src_dir in _SRC_DIRS:
        for path in sorted(src_dir.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
                    continue
                left = node.left
                if not (isinstance(left, ast.BinOp) and isinstance(left.op, ast.Add)):
                    continue
                if (
                    isinstance(left.left, ast.BinOp)
                    and isinstance(left.left.op, ast.Mult)
                    and isinstance(left.right, ast.BinOp)
                    and isinstance(left.right.op, ast.Mult)
                ):
                    count += 1
    return count


def test_execution_positions_module_is_gone() -> None:
    assert find_spec("quant.execution.positions") is None, (
        "quant.execution.positions should have been retired (0 production construction sites; SoT is the broker ledger + Nautilus Position)"
    )


def test_shared_position_math_helper_exists() -> None:
    assert find_spec("quant.broker._position_math") is not None, (
        "the average-price upsert logic should have converged into quant.broker._position_math"
    )


def test_the_weighted_average_upsert_has_exactly_one_implementation() -> None:
    got = _weighted_avg_upsert_count()
    assert got == 1, (
        f"broker/execution should hold only one weighted-average upsert implementation (_position_math.apply_fill), "
        f"measured {got} -- the verbatim copies were not fully converged, or were copied again after converging"
    )


def test_boot_reconcile_still_importable_positive_control() -> None:
    """Positive control: the half left by resident reconciliation (boot_reconcile) was not deleted
    by mistake in this ticket.
    """
    import quant.execution.boot_reconcile as br

    assert hasattr(br, "reconcile_boot")


def test_both_paper_brokers_still_importable_positive_control() -> None:
    """Positive control: the two paper brokers are still normal, usable BaseBroker implementations,
    not taken down along with it by this ticket.
    """
    from quant.broker.base import BaseBroker
    from quant.broker.paper import PaperBroker
    from quant.broker.paper_options import PaperOptionsBroker

    assert issubclass(PaperBroker, BaseBroker)
    assert issubclass(PaperOptionsBroker, BaseBroker)


def test_qs_9f45_probe_still_passes_positive_control() -> None:
    """Positive control: after the qs-9f45 reference implementation was repointed to the new helper,
    that probe itself is still green.
    """
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/probes/test_qs_9f45.py", "-q"],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=120,
    )
    assert proc.returncode == 0, (
        f"tests/probes/test_qs_9f45.py should still be green (it is a permanent regression guard, not this ticket's construction site)\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
