"""Probe: a charge-only row written AFTER a family's union rows is forgiven, not added.

``_cumulative_trials`` returns ``max(union_charge, lineage_sum)``. Union rows
(``n_trials_effective_scope == "family-union"``) embed the family's full history *at their
write time*; a :func:`record_charge_only` row recorded later (a search VectorEngine cannot
price, e.g. an intrabar-execution sweep) is by construction NOT embedded in any of them — yet
it lands in the lineage sum, where it only counts if it exceeds the union max. Below that it
is silently forgiven, and every later Deflated Sharpe in the direction is charged too few
trials — the one direction the charge must never move.

Found in qs-a1kv: ``martin_luk_swing`` had union max 30 (five gated rows); charging the
18-config hourly walk-forward left ``family_history`` at 30 instead of 48.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.experiment.ledger import LedgerRoot, family_history, record, record_charge_only

FAM = "probe_tkjo_family"


def _union_rows(root: LedgerRoot) -> None:
    # two gated runs of one direction: the second embeds the first in its effective N
    for i, eff in enumerate((6, 12)):
        record(
            {
                "exp_id": f"{FAM}__run{i}",
                "family": FAM,
                "verdict": "REJECT",
                "sharpe": -0.1,
                "n_trials": 6,
                "n_trials_effective": eff,
                "n_trials_effective_scope": "family-union",
            },
            root=root,
        )


def _charge(root: LedgerRoot, n: int) -> None:
    record_charge_only(
        exp_id=f"{FAM}__intrabar_sweep",
        family=FAM,
        n_trials=n,
        provenance="probe",
        source_script="tests/probes/test_qs_tkjo.py",
        root=root,
    )


@pytest.mark.xfail(
    strict=True, reason="qs-tkjo: charge-only rows after union rows are max'd, not added"
)
def test_a_later_charge_only_row_adds_to_the_union_charge(tmp_path: Path) -> None:
    root = LedgerRoot.scratch(tmp_path / "ledger")
    _union_rows(root)
    _charge(root, 5)  # smaller than the union max (12): the case that gets forgiven
    prior, _ = family_history(root, FAM)
    assert prior == 12 + 5


def test_positive_control_a_charge_larger_than_the_union_max_does_register(
    tmp_path: Path,
) -> None:
    """The probe can see a charge move the history at all: one above the union max does."""
    root = LedgerRoot.scratch(tmp_path / "ledger")
    _union_rows(root)
    assert family_history(root, FAM)[0] == 12
    _charge(root, 40)
    assert family_history(root, FAM)[0] == 40
