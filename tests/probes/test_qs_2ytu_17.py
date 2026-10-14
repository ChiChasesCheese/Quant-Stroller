"""Documented searches whose charge never reached the ledger (qs-2ytu.17).

**The claim (under-charge).** Several write-ups report a search and its trial count, but the
ledger has no row for the family. ``family_history`` therefore reads ``prior=0`` for the next
revisit. Examples: ``docs/ideas/post-ipo-first-month.md`` and
``research/rejected/post_ipo_first_month.md`` report 36 trials for ``ipo_first_month``, and the
committed mirror has none of them. The pods listed below are in the same position. Their counts
come from each pod's committed results JSON, its eval script, or its rejected note. The
committed mirror is the ledger CI can read, so the claim is checked against it. The claim
becomes XPASS once the PM promotes ``research/pods/podAE_ledger_audit``'s charge-only rows
into canonical and refreshes the mirror.

**The hypothesis this ticket opened with, and why it is not a claim here (over-charge).** The
ticket suspected that ``full_report_e2e`` (4) and ``report_e2e`` (4) in ``xs_momentum`` were
test-fixture rows leaked into canonical. Three checks say otherwise:

* Neither exp_id appears anywhere in ``tests/``. They are the literal ``exp_id=`` values of
  ``research/full_report_e2e.py`` and ``research/report_e2e.py``. Both are real framework demos
  that run on the committed baseline.
* The rows have no ``ledger_scope``, so they were written before qs-ldg (2026-07-26). They
  reached canonical through ``promote_scratch`` in qs-6yyk.11 (#685, 2026-08-16), as two of the
  10 orphan verdicts from ``worktree_ledger_leftovers_20260704``. The "2026-10-12" date is the
  mtime from the ledger sync that delivered them: 505 of the 534 local row files share one
  timestamp, ``Oct 12 01:49:56``.
* A full ``uv run pytest`` run (6127 tests) changed no file in ``~/.quant/ledger``.

ADR-0012 does not allow a red probe for a defect that cannot be shown to exist. What stays
here is a permanent guard for the property the ticket was worried about: under the test suite,
the canonical ledger is a tmp directory, never the developer's.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

from quant.experiment.family_aliases import canonical_family, names_for_family
from quant.experiment.ledger import (
    DEFAULT_CANONICAL,
    MIRROR_SNAPSHOT,
    LedgerRoot,
    _cumulative_trials,
    load_ledger,
    record,
)

_REPO = Path(__file__).resolve().parents[2]
_BACKFILL = _REPO / "research" / "pods" / "podAE_ledger_audit" / "backfill.py"

#: research direction -> the trial count its committed write-up states, minimum.
#: ``cn_call_auction``'s documented 26 is the zz1000 receipt alone. The doc-only hs300 run that
#: the backfill also charges is not in this floor.
DOCUMENTED: dict[str, int] = {
    "ipo_first_month": 36,  # 20 + 12 + 4, research/rejected/post_ipo_first_month.md
    "ipo_first_month_naive": 1,
    "cn_vrp_overlay": 6,  # research/rejected/cn_vrp_overlay.md
    "margin_flow_long": 5,  # research/rejected/margin_flow.md
    "margin_flow_naked_long": 1,  # podD eval.py arm
    "margin_flow_ls": 1,  # podD eval.py arm
    "billboard_flow": 4,  # research/rejected/billboard_flow.md
    "earnings_preannouncement": 41,  # podL results_cn_preannounce.json: 5 + 15 + 21
    "cn_call_auction": 26,  # podJ results_zz1000.json
    "cn_futures_member": 7,  # podK eval.py N_NEW_TRIALS minus the carry + control arms
    "cn_fut_tsmom_control": 1,  # podK control arm
}


def _shortfalls(ledger: pd.DataFrame) -> dict[str, tuple[int, int]]:
    """direction -> (charged, documented) for every direction charged less than documented."""
    out: dict[str, tuple[int, int]] = {}
    for fam, documented in DOCUMENTED.items():
        rows = (
            ledger[ledger["family"].isin(names_for_family(fam))]
            if "family" in ledger.columns
            else ledger.iloc[:0]
        )
        charged = _cumulative_trials(rows)
        if charged < documented:
            out[fam] = (charged, documented)
    return out


def _backfill_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("podAE_backfill_probe", _BACKFILL)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    # @dataclass resolves string annotations through sys.modules[cls.__module__]
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.xfail(
    strict=True,
    reason="qs-2ytu.17: documented searches (ipo_first_month 36, podA/D/E/F/F2/J/K/L) have no "
    "ledger rows in the committed mirror, so family_history reads prior=0 for them",
)
def test_every_documented_search_is_charged_in_the_mirror() -> None:
    mirror = load_ledger(_REPO / MIRROR_SNAPSHOT)
    assert _shortfalls(mirror) == {}


def test_the_shortfall_detector_fires_on_an_empty_history_positive_control() -> None:
    """With an empty history, every documented direction must show as under-charged."""
    found = _shortfalls(pd.DataFrame({"exp_id": [], "family": []}))
    assert set(found) == set(DOCUMENTED)


def test_the_pod_ae_backfill_closes_every_shortfall_positive_control(tmp_path: Path) -> None:
    """The proposed fix is sufficient. The pod's charge-only rows, read alone, meet every
    documented count. They are REJECT, metric-free and sourced, so they cannot pass anything."""
    mod = _backfill_module()
    mod.write(LedgerRoot.scratch(tmp_path))
    rows = load_ledger(LedgerRoot.scratch(tmp_path))

    assert _shortfalls(rows) == {}
    assert (rows["verdict"] == "REJECT").all()
    assert rows["sharpe"].isna().all()
    assert rows["charge_only"].all()
    assert rows["charge_provenance"].str.len().gt(0).all()
    # every backfilled direction is one the probe knows the documented floor for
    assert {canonical_family(f) for f in rows["family"]} == set(DOCUMENTED)


def test_the_suite_canonical_ledger_is_never_the_developer_one(tmp_path: Path) -> None:
    """Guard for the falsified over-charge hypothesis. Under pytest, ``LedgerRoot.canonical()``
    resolves to the per-test tmp dir set by ``tests/conftest.py``. A row written there must not
    land in ``~/.quant/ledger``."""
    canon = LedgerRoot.canonical()
    assert canon.path != DEFAULT_CANONICAL
    written = record({"exp_id": "qs_2ytu_17_guard", "family": "probe"}, root=canon)
    assert DEFAULT_CANONICAL not in written.parents
    assert not (DEFAULT_CANONICAL / "qs_2ytu_17_guard.parquet").exists()
