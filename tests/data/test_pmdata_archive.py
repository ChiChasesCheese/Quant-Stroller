"""PMData archiver: local budget accounting of the trial quota + idempotent skip. Zero network."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.pmdata_archive import Budget, plan_slug_pulls


def test_budget_counts_and_refuses_when_exhausted(tmp_path: Path) -> None:
    b = Budget(tmp_path / "budget.json", slug_limit=3, day_limit=1)
    assert b.slug_remaining() == 3
    b.spend_slug()
    b.spend_slug()
    assert b.slug_remaining() == 1
    b.spend_slug()
    with pytest.raises(RuntimeError, match="slug"):
        b.spend_slug()
    # Persistence: reopening the same month does not reset the accounting
    b2 = Budget(tmp_path / "budget.json", slug_limit=3, day_limit=1)
    assert b2.slug_remaining() == 0


def test_plan_slug_pulls_idempotent_skip(tmp_path: Path) -> None:
    out = tmp_path / "raw" / "pmdata" / "onchain_fills"
    out.mkdir(parents=True)
    (out / "already-there.parquet").write_bytes(b"x")
    plan = plan_slug_pulls(["already-there", "new-one"], data_type="onchain_fills", root=tmp_path)
    assert plan == ["new-one"]
