"""Probe: a second sweep of the same family silently OVERWRITES the first one's rows.

``experiment.search.sweep`` names every run ``f"{family}_{i}"`` and the ledger stores one
immutable file per ``exp_id``. So round 2 of a research direction, run under the same
family spelling, writes ``<family>_0.parquet`` on top of round 1's ``<family>_0.parquet``.

That is not a cosmetic clash. The whole point of keeping a family's history is the
cumulative multiple-testing charge (``ledger.family_history``): a revisit is supposed to be
charged for every prior search of that direction. A mechanism that DELETES prior rows as a
side effect of revisiting is leniency built into the plumbing — the one direction the
charge must never move. It also destroys delivered verdicts: the overwritten row is a
different experiment wearing the first one's name.

Found in qs-ipo1m (PR #677) when round 2 of ``ipo_first_month`` began overwriting round 1's
ledger; worked around there by registering a second family spelling in
``config/family_aliases.json``, which is a workaround and not the fix — nothing stops the
next caller from reusing the spelling.

The fix belongs in ``sweep``: derive ``exp_id`` from something that distinguishes runs
(a content hash of the params + a run stamp), or refuse to write over an existing
``exp_id`` whose params differ.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.experiment.search import sweep


def _bundle() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=(len(dates), 6)), axis=0)),
        index=dates,
        columns=[f"A{i}" for i in range(6)],
    )
    return {"close": close}


def _factory(top: int):
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        r = bundle["close"].pct_change(20, fill_method=None)
        sel = (r.rank(axis=1, ascending=False) <= top).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    return signal


def _run(root: Path, family: str) -> pd.DataFrame:
    return sweep(
        _factory,
        _bundle(),
        grid={"top": [1, 2]},
        family=family,
        lookback=20,
        holding=5,
        ledger_root=root,
    )


@pytest.mark.xfail(
    strict=True,
    reason="qs-sweepid: a second sweep of one family overwrites the first round's ledger rows",
)
def test_a_second_sweep_of_one_family_does_not_destroy_the_first_rounds_rows(
    tmp_path: Path,
) -> None:
    """Two rounds of one direction must leave TWO sets of rows, not one."""
    _run(tmp_path, "probe_family")
    first = {p.name for p in tmp_path.glob("probe_family*.parquet")}
    _run(tmp_path, "probe_family")
    after = {p.name for p in tmp_path.glob("probe_family*.parquet")}

    assert len(after) > len(first), (
        f"round 2 produced no new ledger rows: {sorted(after)} — it overwrote round 1's"
    )


def test_positive_control_two_distinct_families_keep_their_own_rows(tmp_path: Path) -> None:
    """The same two rounds under DIFFERENT spellings do keep both sets.

    Without this control the xfail above could be passing for a boring reason (the sweep
    writing nothing at all); it shows the ledger does record a second round when the
    exp_id does not collide.
    """
    _run(tmp_path, "probe_family_a")
    first = {p.name for p in tmp_path.glob("probe_family_*.parquet")}
    _run(tmp_path, "probe_family_b")
    after = {p.name for p in tmp_path.glob("probe_family_*.parquet")}

    assert len(after) > len(first)
