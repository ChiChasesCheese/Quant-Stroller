"""Charge-only rows: a lost search's trial count, readable by every ledger consumer (qs-2ytu.17)."""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import pytest

from quant.experiment.ledger import (
    CHARGE_ONLY_COLUMN,
    LedgerRoot,
    family_history,
    load_ledger,
    record,
    record_charge_only,
    scoreboard,
)
from quant.experiment.ledger_sync import row_fingerprint, sync_ledgers


def _charge(root: Path, exp_id: str, family: str, n: int, **kw: object) -> Path:
    return record_charge_only(
        exp_id=exp_id,
        family=family,
        n_trials=n,
        provenance="docs/ideas/x.md",
        source_script="research/pods/podAE_ledger_audit/backfill.py",
        root=LedgerRoot.scratch(root),
        **kw,  # type: ignore[arg-type]
    )


def test_the_row_carries_a_charge_and_nothing_a_reader_could_act_on(tmp_path: Path) -> None:
    _charge(tmp_path, "bf_a", "fam_a", 6, note="why", arm="strategy", stack="overlay")
    (row,) = load_ledger(LedgerRoot.scratch(tmp_path)).to_dict("records")

    assert row["verdict"] == "REJECT"
    assert math.isnan(row["sharpe"])
    assert row["n_trials"] == 6
    assert bool(row[CHARGE_ONLY_COLUMN])
    assert row["charge_provenance"] == "docs/ideas/x.md"
    assert row["ledger_scope"] == "scratch"
    assert not any(k.startswith("gate_") for k in row)
    assert "n_trials_effective" not in row


@pytest.mark.parametrize(
    ("n", "kwargs"),
    [
        (0, {}),
        (-3, {}),
        (1, {"arm": "benchmark"}),
        (1, {"stack": "sleeve"}),
    ],
)
def test_malformed_charges_are_refused(tmp_path: Path, n: int, kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _charge(tmp_path, "bf", "fam", n, **kwargs)


def test_unsourced_charges_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="provenance"):
        record_charge_only(
            exp_id="bf",
            family="fam",
            n_trials=3,
            provenance=" ",
            source_script="x.py",
            root=LedgerRoot.scratch(tmp_path),
        )


def test_the_charge_raises_family_history_without_touching_dispersion(tmp_path: Path) -> None:
    """Three measured rows give a dispersion. A charge-only row adds its trials to the prior and
    leaves the dispersion alone, because NaN Sharpes are not measurements."""
    for i, sr in enumerate((0.1, 0.5, 0.9)):
        record(
            {"exp_id": f"m{i}", "family": "fam", "verdict": "REJECT", "sharpe": sr, "n_trials": 1},
            root=LedgerRoot.scratch(tmp_path),
        )
    prior_before, std_before = family_history(LedgerRoot.scratch(tmp_path), "fam")
    _charge(tmp_path, "bf", "fam", 20)
    prior_after, std_after = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert (prior_before, prior_after) == (3, 23)
    assert std_after == pytest.approx(std_before)


def test_registered_alias_lineages_sum(tmp_path: Path) -> None:
    """ipo_first_month's three registered spellings each carry a lineage. They sum to the
    documented 36 (config/family_aliases.json)."""
    _charge(tmp_path, "r1", "ipo_first_month", 20)
    _charge(tmp_path, "r2", "ipo_first_month_v2", 12)
    _charge(tmp_path, "r3", "ipo_first_month_v3", 4)
    assert family_history(LedgerRoot.scratch(tmp_path), "ipo_first_month_v3")[0] == 36


def test_preannouncement_spellings_are_one_direction(tmp_path: Path) -> None:
    """podL charged 41 = 5 (podF, earnings_preannouncement) + 15 (podF2) + 21 (podL), both
    under earnings_preannounce_neutral. The alias makes the ledger read the same 41."""
    _charge(tmp_path, "f", "earnings_preannouncement", 5)
    _charge(tmp_path, "f2", "earnings_preannounce_neutral", 15)
    _charge(tmp_path, "l", "earnings_preannounce_neutral", 21)
    assert family_history(LedgerRoot.scratch(tmp_path), "earnings_preannouncement")[0] == 41


def test_the_scoreboard_renders_a_charge_only_family(tmp_path: Path) -> None:
    """A family with only charge-only rows stays on the board as REJECT, with no Sharpe and
    the full cum_trials. Next to it, a measured family keeps its own headline."""
    _charge(tmp_path, "bf", "lost_fam", 36)
    record(
        {"exp_id": "m", "family": "measured", "verdict": "REJECT", "sharpe": 0.4, "n_trials": 2},
        root=LedgerRoot.scratch(tmp_path),
    )
    board = scoreboard(load_ledger(LedgerRoot.scratch(tmp_path))).set_index("family")

    assert board.loc["lost_fam", "verdict"] == "REJECT"
    assert pd.isna(board.loc["lost_fam", "sharpe"])
    assert board.loc["lost_fam", "cum_trials"] == 36
    assert board.loc["measured", "sharpe"] == pytest.approx(0.4)


def test_sync_treats_identical_charge_rows_as_identical(tmp_path: Path) -> None:
    """ledger_sync hashes non-null cells, so a NaN Sharpe cannot turn a copied row into a
    false conflict."""
    left, right = tmp_path / "l", tmp_path / "r"
    a = _charge(left, "bf", "fam", 4)
    b = _charge(right, "bf", "fam", 4)
    assert row_fingerprint(a) == row_fingerprint(b)
    assert sync_ledgers(left, right).ok
