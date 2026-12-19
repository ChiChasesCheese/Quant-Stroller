"""qs-e1nu.23: the scoreboard reads "no arm declared" as "candidate strategy arm" -- the most
permissive direction.

`scoreboard()` has a single line: ``df["arm"] = df["arm"].fillna("strategy")``. It
**silently grandfathers** history rows from the pre-arm era in as candidate strategy arms, so two
kinds of rows that must never count as family results make the board under false names:

* ``top_overlay_rig``: the honest rerun of qs-hbo7 declared four naive baselines as
  ``arm="control"`` (``n_trials_effective`` 30-45), but the ``_derisk_0.5`` / ``_derisk_1`` rows
  are stale rows the rerun **cannot reach** (``arm`` empty, ``n_trials_effective`` 5/10,
  ``benchmark_sharpe`` still the old 0.709566). The docstring of ``research/top_overlay_e2e.py``
  itself says those two exp_ids are look-ahead oracles -- "an upper bound proving the rig, never
  a result", and "cannot self-heal — nothing honest may carry those names". Today they are the
  top of the whole overlay segment: PASS 1.010 / 0.886.
* ``top_cn_issuance``: six rows with ``arm`` **entirely empty** (zero declarations). Its only two
  PASSes are ``_base_voltarget`` 0.447 and ``_guard_nearhigh`` 0.494 -- the **identical exp_id
  suffixes** in the sister family are explicitly declared ``arm="control"``
  (``top_issuance_supply_guard_nearhigh`` etc.), meaning the top of the board is its own control
  arm.

The third is on the read side: ``load_ledger`` reads the whole directory in one duckdb glob, and
under ADR-0004's lock-free parallel writes, three scripts writing the main ledger at once can hit
a ``TProtocolException`` (a serial re-read afterwards is clean, no file is corrupted). **The race
is resolved by retrying, the same for every caller; the degradation for "the file persistently
cannot be read" is an explicit opt-in at the call site (``tolerate_unreadable=True``) -- only
the display surfaces use it.** The billing path (``family_history`` -> ``finish_experiment``)
still raises: a degraded read would trade one loud crash for a silent undercount of N, and that
shrunken N would be written permanently into the append-only log.

**About this file's fixtures, stated plainly**: the temp file of ``record()`` is
``.{exp_id}.{pid}.tmp`` and that of ``promote_scratch`` is ``.{stem}.{pid}.promote.tmp``,
**neither matches ``*.parquet``**, so the TProtocolException in production was not a read of a
half-written ``.parquet`` but a race in duckdb's listing/metadata of a directory under churn.
Here we build it by "mixing a truncated parquet into the directory", which covers **the same
fault-tolerance path** (a file that cannot be read must not blind the whole history) without
claiming to reproduce that TProtocolException.

The iron rule of ADR-0004: **change the projection, not the log**. The append-only event log
changes not one row; whether the two oracle rows physically stay in the main ledger is the
owner's decision; the projection is only responsible for not presenting them.

All four claims were red when the ticket was filed (absorbed by `xfail(strict=True)`) and turned
green in this ticket's fix, with the markers removed -- the red version is in the commit history
(see the first commit of this file), and they are permanent regression guards from now on.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from quant.experiment.ledger import (
    ARM_UNDECLARED,
    LedgerReadDegraded,
    family_history,
    load_ledger,
    scoreboard,
)

_SNAPSHOT = Path(__file__).resolve().parents[2] / "research" / "ledger_snapshot.parquet"


def _row(
    family: str,
    exp_id: str,
    sharpe: float,
    *,
    arm: str | None,
    verdict: str = "REJECT",
    stack: str = "overlay",
    n_trials: int = 5,
    n_trials_effective: float | None = None,
) -> dict[str, Any]:
    return {
        "exp_id": exp_id,
        "family": family,
        "arm": arm,
        "verdict": verdict,
        "sharpe": sharpe,
        "stack": stack,
        "market": "us.stock",
        "n_trials": n_trials,
        "n_trials_effective": n_trials if n_trials_effective is None else n_trials_effective,
        "n_trials_effective_scope": "local",
        "benchmark_sharpe": 0.7,
        "ts_n_obs": 5000,
        "dsr_prob": 0.99,
    }


def _rig_ledger() -> pd.DataFrame:
    """The shape of ``top_overlay_rig``: four **declared** control arms + two stale oracle rows
    with an empty arm."""
    return pd.DataFrame(
        [
            _row("rig", "rig_naked_control", 0.610494, arm="control", n_trials_effective=30),
            _row("rig", "rig_base_ddguard", 0.588339, arm="control", n_trials_effective=40),
            _row("rig", "rig_base_voltarget", 0.516583, arm="control", n_trials_effective=45),
            _row("rig", "rig_base_ma200", 0.490784, arm="control", n_trials_effective=35),
            # the two rows the rerun cannot reach: arm empty, highest score, top of the board
            # today under a false name
            _row("rig", "rig_derisk_1", 1.010494, arm=None, verdict="PASS", n_trials_effective=10),
            _row("rig", "rig_derisk_0.5", 0.885881, arm=None, verdict="PASS", n_trials_effective=5),
        ]
    )


# --------------------------------------------------------------------------------------
# Claim 1: families already declare arm now, so a row that never declared one is not a
# candidate (top_overlay_rig)
# --------------------------------------------------------------------------------------


def test_an_undeclared_row_does_not_outrank_a_familys_declared_arms() -> None:
    sb = scoreboard(_rig_ledger())
    assert list(sb["family"]) == ["rig"]  # the family must not vanish from the board
    row = sb.iloc[0]
    assert row["verdict"] != "PASS", (
        "a row with no arm declared is read as a candidate arm; its PASS must not count as the "
        "family verdict"
    )
    assert not (pd.notna(row["sharpe"]) and float(row["sharpe"]) == pytest.approx(1.010494)), (
        "1.010 is a stale oracle row with an empty arm; it must not count as the family's result"
    )


def test_the_committed_snapshot_shows_no_undeclared_overlay_pass() -> None:
    """Acceptance point on the real snapshot: an overlay verdict is comparative by nature, and
    without saying which side it stands on it cannot support a PASS."""
    sb = scoreboard(load_ledger(_SNAPSHOT))
    assert "arm" in sb.columns, (
        "the scoreboard must let readers see whether the top row is a declared candidate"
    )
    undeclared = sb[sb["arm"] == ARM_UNDECLARED]
    # First prove the sieve bites something: the real snapshot really has an undeclared top row,
    # otherwise the assertion below would pass vacuously.
    assert not undeclared.empty, (
        "the snapshot has no undeclared top row -- this assertion would pass vacuously"
    )
    fake = undeclared[(undeclared["stack"] == "overlay") & (undeclared["verdict"] == "PASS")]
    assert fake.empty, (
        f"undeclared-arm overlay rows still make the board as PASS: {list(fake['family'])}"
    )


def test_top_cn_issuance_fake_pass_is_gone() -> None:
    """The row the ticket names: ``_guard_nearhigh`` 0.494 -- the same suffix is a control in the
    sister family."""
    sb = scoreboard(load_ledger(_SNAPSHOT)).set_index("family")
    assert "top_cn_issuance" in sb.index, (
        "the family itself must stay on the board (the honest N must not shrink)"
    )
    assert sb.loc["top_cn_issuance", "verdict"] != "PASS"


# --------------------------------------------------------------------------------------
# Claim 2: load_ledger hitting a parallel write must not blind the whole history
# --------------------------------------------------------------------------------------


def _seed(root: Path, n: int = 2) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        pd.DataFrame([_row("fam", f"e{i}", 0.1 * i, arm="strategy")]).to_parquet(
            root / f"e{i}.parquet", index=False
        )
    return root


def test_load_ledger_survives_a_half_written_parquet(tmp_path: Path) -> None:
    root = _seed(tmp_path / "led")
    good = (root / "e0.parquet").read_bytes()
    (root / "half.parquet").write_bytes(good[: len(good) // 2])  # half-written / truncated
    # Skipping must never be silent: one row unread = one trial fee uncollected, and under-
    # collection is the only direction that must never happen quietly.
    with pytest.warns(LedgerReadDegraded, match="UNDER-charge") as caught:
        df = load_ledger(root, tolerate_unreadable=True)
    assert sorted(df["exp_id"]) == ["e0", "e1"], "complete rows must still be read out as usual"
    assert "half.parquet" in str(caught[0].message), "the warning must name which file dropped out"
    # And the billing side must never get here at all: tolerance is declared by the call site
    # itself, the default still raises (see test_ledger_root).
    with pytest.raises(duckdb.Error):
        load_ledger(root)


# --------------------------------------------------------------------------------------
# Positive controls: the detection logic really fires / the fix must not touch the normal path
# --------------------------------------------------------------------------------------


def test_a_declared_strategy_arm_still_ranks_normally_positive_control() -> None:
    """Normally declared rows rank as usual -- the fix targets only "undeclared", and must not
    punish families that did declare."""
    led = pd.DataFrame(
        [
            _row("mvt", "mvt_raw", 0.900, arm="control"),
            _row("mvt", "mvt_vt", 0.879, arm="strategy", verdict="PASS"),
        ]
    )
    row = scoreboard(led).iloc[0]
    assert float(row["sharpe"]) == pytest.approx(0.879)
    assert row["verdict"] == "PASS"
    assert float(row["control_sharpe"]) == pytest.approx(0.900)
    assert bool(row["beats_control"]) is False


def test_a_pre_arm_alpha_family_is_still_a_candidate_positive_control() -> None:
    """The whole pre-arm history (122 of 143 families) must not be hollowed out by this
    tightening: with no declaration at all and a verdict that is not comparative (alpha vs zero),
    undeclared rows are still read as candidates."""
    led = pd.DataFrame([_row("some_alpha", "legacy", 0.7, arm=None, verdict="PASS", stack="alpha")])
    row = scoreboard(led).iloc[0]
    assert float(row["sharpe"]) == pytest.approx(0.7)
    assert row["verdict"] == "PASS"


def test_the_honest_n_is_untouched_by_the_demotion_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**Never relax**: degradation happens only on the projection side, and cumulative billing
    must not under-collect by a cent (ADR-0004 change the projection, not the log)."""
    # family_history re-reads the canonical ledger for a scratch root (never-lenient), so point
    # it at an empty directory to stay closed
    monkeypatch.setenv("QUANT_LEDGER", str(tmp_path / "empty_canonical"))
    root = tmp_path / "led"
    root.mkdir()
    for r in _rig_ledger().to_dict("records"):
        pd.DataFrame([r]).to_parquet(root / f"{r['exp_id']}.parquet", index=False)
    prior, _ = family_history(root, "rig")
    assert prior == 45, (
        "45 = max n_trials_effective across lineages; degradation must not make it smaller"
    )
    sb = scoreboard(load_ledger(root))
    assert int(sb.iloc[0]["cum_trials"]) == 45
    assert int(sb.iloc[0]["n_runs"]) == 6, (
        "all six searches happened; none may vanish from the books"
    )


def test_the_truncated_fixture_really_is_unreadable_positive_control(tmp_path: Path) -> None:
    """The probe's fixture must really bite: reading the truncated file alone should raise a
    duckdb error."""
    root = _seed(tmp_path / "led", n=1)
    good = (root / "e0.parquet").read_bytes()
    bad = root / "half.parquet"
    bad.write_bytes(good[: len(good) // 2])
    with pytest.raises(duckdb.Error):
        duckdb.sql(f"SELECT * FROM read_parquet('{bad}', union_by_name=true)").df()


def test_a_complete_ledger_dir_loads_every_row_positive_control(tmp_path: Path) -> None:
    """Fault tolerance must not become "quietly reading less": with a clean directory, not one
    row may be lost."""
    root = _seed(tmp_path / "led", n=4)
    assert sorted(load_ledger(root)["exp_id"]) == ["e0", "e1", "e2", "e3"]
