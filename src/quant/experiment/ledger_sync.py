"""Replicate the canonical ledger between machines — conflict-DETECTING, never conflict-hiding.

The canonical ledger lives outside any worktree (``$QUANT_LEDGER``, ADR-0009) and this laptop
and fornax each hold one, so the single history the cumulative Deflated-Sharpe charge is
derived from is in fact two histories that drift apart. Replicating them is therefore not a
convenience: an un-synced half is the same under-charge as a fragmented root (qs-ldg), only
arriving through *replication* instead of storage topology.

**Why this is not one line of rsync.** The obvious plan is ``rsync --ignore-existing`` both
ways, justified by "rows are immutable and named by ``exp_id``, so the two copies are equal".
That justification does not hold for the code that actually writes rows, and where it fails
``--ignore-existing`` does not avoid a conflict — it *resolves* one, silently, in favour of
whichever side the copy reached first. Two real breakages (both pinned in
``tests/experiment/test_ledger_sync.py``):

* :func:`quant.experiment.ledger.record` stamps ``ledger_scope`` from the ROOT it was handed,
  so the same experiment is ``canonical`` here and ``scratch`` in a fornax batch;
* :func:`quant.experiment.search._record_plateau` re-writes an already-recorded ``exp_id``
  with sweep-level columns, so a ledger file is write-once-per-run but NOT immutable.

So this module compares CONTENT, and splits the two cases the failure modes actually are:

* ``ledger_scope`` is provenance — it describes the root that wrote the row, not the
  experiment, and it legitimately differs per machine (``promote_scratch`` already leaves
  "scratch"-stamped rows sitting in the canonical directory). It is excluded from the content
  fingerprint and reported separately, so it stays visible without making every synced row a
  false alarm.
* anything else differing for one ``exp_id`` is a genuine disagreement about a verdict. It is
  reported, both versions are kept (the peer's copy is quarantined under ``_conflicts/``, a
  subdirectory :func:`~quant.experiment.ledger.load_ledger`'s non-recursive glob cannot see,
  so a duplicate ``exp_id`` can never inflate ``n_runs`` or the charge), and NOTHING is
  overwritten. Resolving it is a human's call — a silently discarded verdict is the one
  outcome a multiple-testing charge must never produce.

Rows present on only one side are copied across, which is the 99% case and is exactly the
idempotent, order-free merge the immutable-log design promised.

CLI (also the body of ``scripts/sync_ledger.sh``)::

    uv run python -m quant.experiment.ledger_sync LEFT RIGHT [--dry-run]

Exit status is non-zero when content conflicts exist, so a cron wrapper fails loudly.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, final

import numpy as np
import pandas as pd

#: Columns describing WHERE a row was written rather than WHAT was measured. Excluded from the
#: content fingerprint; divergence is reported, never treated as a conflicting verdict.
PROVENANCE_COLUMNS: frozenset[str] = frozenset({"ledger_scope"})

#: Sub-directory holding the peer's version of a conflicting row. Deliberately a directory:
#: ``load_ledger`` globs ``*.parquet`` non-recursively, so quarantined rows are preserved on
#: disk while staying out of every read path.
CONFLICT_DIR = "_conflicts"

DivergenceKind = Literal["content", "provenance"]


@final
@dataclass(frozen=True, slots=True)
class Divergence:
    """One ``exp_id`` the two ledgers disagree about."""

    exp_id: str
    kind: DivergenceKind
    left: str
    right: str

    def describe(self) -> str:
        return f"{self.exp_id}: {self.kind} left={self.left} right={self.right}"


@final
@dataclass(frozen=True, slots=True)
class SyncReport:
    """What a sync did and, more importantly, what it refused to do."""

    copied_to_left: tuple[str, ...]
    copied_to_right: tuple[str, ...]
    identical: tuple[str, ...]
    conflicts: tuple[Divergence, ...]
    provenance_divergences: tuple[Divergence, ...]
    dry_run: bool = False

    @property
    def ok(self) -> bool:
        """True when the two ledgers now agree — content conflicts are the only blocker."""
        return not self.conflicts

    def summary(self) -> str:
        head = (
            f"{'DRY RUN — ' if self.dry_run else ''}"
            f"→left {len(self.copied_to_left)} · →right {len(self.copied_to_right)} · "
            f"same {len(self.identical)} · scope-diff {len(self.provenance_divergences)} · "
            f"CONFLICT {len(self.conflicts)}"
        )
        if not self.conflicts:
            return head
        return "\n".join([head, *(f"  ! {c.describe()}" for c in self.conflicts)])


def _is_null(value: Any) -> bool:
    """Null for hashing purposes. List-valued cells (``factor_ids``) come back as ndarrays,
    where ``pd.isna`` is element-wise and its truth value raises; empty == absent."""
    if isinstance(value, (list, tuple, np.ndarray)):
        return len(value) == 0
    return bool(pd.isna(value))


def _cell(value: Any) -> str:
    """Canonical text for one parquet cell, stable across writer versions and dtypes."""
    if isinstance(value, (list, tuple, np.ndarray)):
        return "[" + ",".join(_cell(v) for v in value) + "]"
    item = value.item() if hasattr(value, "item") else value
    if isinstance(item, bool):
        return str(item)
    if isinstance(item, float):
        return repr(float(item))
    if isinstance(item, int):
        return str(int(item))
    return str(item)


def row_fingerprint(path: Path) -> str:
    """Content hash of a ledger file: null cells and provenance columns dropped, then sorted.

    Dropping nulls is what makes schema evolution a non-event — ``load_ledger`` reads an
    absent column as NULL (``union_by_name``), so "column missing" and "column NULL" are the
    same statement and must hash the same. Comparing raw bytes would instead flag every row
    written by a different pandas/pyarrow build as a conflict.
    """
    frame = pd.read_parquet(path)
    records = []
    for _, row in frame.iterrows():
        cells = [
            f"{key}={_cell(row[key])}"
            for key in sorted(map(str, row.index))
            if key not in PROVENANCE_COLUMNS and not _is_null(row[key])
        ]
        records.append("|".join(cells))
    payload = "\n".join(sorted(records))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _provenance(path: Path) -> str:
    frame = pd.read_parquet(path)
    if frame.empty or "ledger_scope" not in frame.columns:
        return "-"
    values = sorted({"-" if pd.isna(v) else str(v) for v in frame["ledger_scope"]})
    return ",".join(values)


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.stem}.{os.getpid()}.sync.tmp"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)  # a concurrent load_ledger never sees a half-written parquet


def _rows(root: Path) -> dict[str, Path]:
    """``exp_id`` → file, keyed by filename because that IS the ledger's write model."""
    if not root.is_dir():
        return {}
    return {p.stem: p for p in sorted(root.glob("*.parquet"))}


def sync_ledgers(left: Path | str, right: Path | str, *, dry_run: bool = False) -> SyncReport:
    """Bidirectionally merge two ledger directories on the local filesystem.

    Both arguments are plain directories on purpose: the remote machine is handled by rsyncing
    it into a staging directory first (``scripts/sync_ledger.sh``), which keeps every decision
    in one testable place and off the borrowed host.
    """
    left_dir, right_dir = Path(left), Path(right)
    left_rows, right_rows = _rows(left_dir), _rows(right_dir)

    to_left = tuple(sorted(set(right_rows) - set(left_rows)))
    to_right = tuple(sorted(set(left_rows) - set(right_rows)))
    identical: list[str] = []
    conflicts: list[Divergence] = []
    provenance: list[Divergence] = []

    for exp_id in sorted(set(left_rows) & set(right_rows)):
        lp, rp = left_rows[exp_id], right_rows[exp_id]
        lf, rf = row_fingerprint(lp), row_fingerprint(rp)
        if lf != rf:
            conflicts.append(Divergence(exp_id, "content", lf, rf))
            continue
        identical.append(exp_id)
        ls, rs = _provenance(lp), _provenance(rp)
        if ls != rs:
            provenance.append(Divergence(exp_id, "provenance", ls, rs))

    if not dry_run:
        for exp_id in to_left:
            _atomic_copy(right_rows[exp_id], left_dir / f"{exp_id}.parquet")
        for exp_id in to_right:
            _atomic_copy(left_rows[exp_id], right_dir / f"{exp_id}.parquet")
        for conflict in conflicts:
            # keep BOTH: each side gains the peer's version, quarantined out of every read
            # path. Nothing is overwritten and nothing is dropped.
            _atomic_copy(
                right_rows[conflict.exp_id],
                left_dir / CONFLICT_DIR / f"{conflict.exp_id}.peer.parquet",
            )
            _atomic_copy(
                left_rows[conflict.exp_id],
                right_dir / CONFLICT_DIR / f"{conflict.exp_id}.peer.parquet",
            )

    return SyncReport(
        copied_to_left=to_left,
        copied_to_right=to_right,
        identical=tuple(identical),
        conflicts=tuple(conflicts),
        provenance_divergences=tuple(provenance),
        dry_run=dry_run,
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("left", type=Path, help="local ledger directory (usually $QUANT_LEDGER)")
    ap.add_argument("right", type=Path, help="peer ledger directory (usually an rsync staging dir)")
    ap.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    args = ap.parse_args(argv)

    report = sync_ledgers(args.left, args.right, dry_run=args.dry_run)
    print(report.summary())
    for div in report.provenance_divergences:
        print(f"  ~ {div.describe()}")
    return 0 if report.ok else 1


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
