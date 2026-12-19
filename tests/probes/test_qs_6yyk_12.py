"""Rejected pod factor modules moved out of src/quant/alpha (qs-6yyk.12, shrink epic qs-6yyk).

Evidence (audit A1, AST inbound census): the only inbound edges of 17 modules inside ``src`` are
references among themselves; the only real consumers are ``research/pods/pod*/eval.py`` and
their own tests -- each already judged REJECT in ``research/pods/BATCH_REPORT.md`` or the
corresponding ledger. 17 modules = 15 pod factor families (the ``earnings_preannouncement``
series counts as three files).

**2026-08-18 user criterion narrowed:** statically "zero importers" != unused -- the shrink may
only delete RETIRED / OUTDATED / DUPLICATE, not toolbox functions. ``orthogonalize.py``
(``gram_schmidt_orthogonalize`` / ``symmetric_orthogonalize``, general signal-orthogonalization
utilities, not the private implementation of some REJECT factor) therefore **stays in**
``src/quant/alpha`` and does not move out with the pod factor modules -- even though its only
src consumer at the time (``earnings_preannouncement_v2``) moved to research/ together with
them. ``research/pods/podF2_preannounce_neutral/earnings_preannouncement_v2.py`` keeps doing
``from quant.alpha.orthogonalize import gram_schmidt_orthogonalize`` (modules under
research/pods are allowed to import ``quant.*`` anyway).

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
so it carries **no** xfail marker -- its role is a permanent regression guard (if anyone adds
these modules back into ``src/quant/alpha`` it goes red immediately).

The positive control pins "the probe measures these 17 modules, not the alpha package as a
whole": modules still genuinely consumed in src, such as ``features`` / ``providers`` /
``cn_option_variance`` / ``deribit_variance`` / ``combo`` / ``catalog``, and ``orthogonalize``
(a toolbox function kept in src, together with its re-export in ``alpha/__init__.py``), must
remain importable; ``python -m quant.probes`` must still run through, and ``test_qs_e1nu_7``
(whose import changed and which should remain registered and green) must be unaffected.
"""

from __future__ import annotations

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

import quant.alpha as alpha

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The 17 already-REJECTed pod factor modules (the ``earnings_preannouncement`` series counts as
#: three). ``orthogonalize`` is not here -- it is a general toolbox function kept in src
#: (2026-08-18 user criterion).
RETIRED_MODULES = (
    "quant.alpha.cn_lockup_supply",
    "quant.alpha.cn_futures_member",
    "quant.alpha.cn_call_auction",
    "quant.alpha.earnings_preannouncement",
    "quant.alpha.earnings_preannouncement_v2",
    "quant.alpha.earnings_preannouncement_tail",
    "quant.alpha.billboard_flow",
    "quant.alpha.margin_flow",
    "quant.alpha.shareholder_count",
    "quant.alpha.index_reconstitution",
    "quant.alpha.fundamental_events",
    "quant.alpha.overnight_execution",
    "quant.alpha.net_share_issuance",
    "quant.alpha.ipo_event",
    "quant.alpha.directional_change",
    "quant.alpha.intraday",
    "quant.alpha.expiry_calendar",
)

#: Positive control: modules still genuinely consumed in src (or core cross-sectional operators /
#: big providers / general toolbox) must remain importable. ``orthogonalize`` is the one module
#: in this ticket that "almost got moved and was judged to stay".
SURVIVING_MODULES = (
    "quant.alpha.features",
    "quant.alpha.providers",
    "quant.alpha.cn_option_variance",
    "quant.alpha.deribit_variance",
    "quant.alpha.combo",
    "quant.alpha.catalog",
    "quant.alpha.orthogonalize",
)

#: The new home of each retired module under ``research/pods/`` -- a migration is not a deletion, it
#: is a move.
NEW_HOMES = {
    "cn_lockup_supply": "research/pods/podI_lockup_supply/cn_lockup_supply.py",
    "cn_futures_member": "research/pods/podK_futures_member/cn_futures_member.py",
    "cn_call_auction": "research/pods/podJ_call_auction/cn_call_auction.py",
    "earnings_preannouncement": "research/pods/podF_preannounce_drift/earnings_preannouncement.py",
    "earnings_preannouncement_v2": (
        "research/pods/podF2_preannounce_neutral/earnings_preannouncement_v2.py"
    ),
    "earnings_preannouncement_tail": (
        "research/pods/podL_preannounce_tail/earnings_preannouncement_tail.py"
    ),
    "billboard_flow": "research/pods/podE_billboard_flow/billboard_flow.py",
    "margin_flow": "research/pods/podD_margin_flow/margin_flow.py",
    "shareholder_count": "research/pods/podG_shareholder_count/shareholder_count.py",
    "index_reconstitution": "research/pods/podB_index_recon/index_reconstitution.py",
    "fundamental_events": "research/pods/_shared/fundamental_events.py",
    "overnight_execution": "research/pods/podO_overnight_recheck/overnight_execution.py",
    "net_share_issuance": "research/pods/_shared/net_share_issuance.py",
    "ipo_event": "research/pods/_shared/ipo_event.py",
    "directional_change": "research/pods/_shared/directional_change.py",
    "intraday": "research/pods/_shared/intraday.py",
    "expiry_calendar": "research/pods/_shared/expiry_calendar.py",
}


@pytest.mark.parametrize("module", RETIRED_MODULES)
def test_retired_pod_modules_are_gone_from_alpha(module: str) -> None:
    assert find_spec(module) is None, (
        f"{module} should have moved out of src/quant/alpha (qs-6yyk.12)"
    )


@pytest.mark.parametrize("module", RETIRED_MODULES)
def test_retired_pod_modules_moved_not_deleted(module: str) -> None:
    """A migration is not a deletion -- every retired module must be findable at its new home under
    research/pods/.
    """
    stem = module.rsplit(".", 1)[-1]
    dest = REPO_ROOT / NEW_HOMES[stem]
    assert dest.is_file(), f"{module} should have moved to {dest.relative_to(REPO_ROOT)}"


def test_orthogonalize_stays_in_src_and_alpha_all_positive_control() -> None:
    """Positive control: ``orthogonalize`` is a toolbox function (not the private implementation of
    some REJECT factor), and stays in src after the 2026-08-18 criterion narrowing -- the
    re-export in ``alpha/__init__.py`` must still be there, proving this ticket did not hit it
    by mistake."""
    assert find_spec("quant.alpha.orthogonalize") is not None
    surviving_symbols = {"gram_schmidt_orthogonalize", "symmetric_orthogonalize"}
    assert surviving_symbols.issubset(alpha.__all__)
    assert all(hasattr(alpha, name) for name in surviving_symbols)


@pytest.mark.parametrize("module", SURVIVING_MODULES)
def test_surviving_alpha_modules_still_importable_positive_control(module: str) -> None:
    """Positive control: the same criterion applied to a surviving module must say "present" --
    proving the probe measures modules, not spelling.
    """
    assert find_spec(module) is not None, f"{module} should not be affected by this ticket"


def test_probes_module_still_runs_and_registers_qs_e1nu_7_positive_control() -> None:
    """``python -m quant.probes`` is the closing gate of this probe mechanism itself (ADR-0012).
    The import in ``test_qs_e1nu_7.py`` was repointed in this ticket
    (``quant.alpha.index_reconstitution`` ->
    ``research.pods.podB_index_recon.index_reconstitution``); it must still be a probe file that
    runs and that ``quant.probes`` can scan -- this ticket must not have silenced it as a
    side effect."""
    result = subprocess.run(
        [sys.executable, "-m", "quant.probes"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    probe_file = REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_7.py"
    assert probe_file.is_file(), (
        "test_qs_e1nu_7.py should not have been deleted by mistake in this ticket"
    )
    from research.pods.podB_index_recon.index_reconstitution import (
        membership_panel,  # noqa: F401 -- import-resolves is the assertion
    )
