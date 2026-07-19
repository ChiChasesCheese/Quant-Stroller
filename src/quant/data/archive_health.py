"""EODHD archive health monitor + cheap pipeline repair — the cron half of the lake.

Three artifacts already describe the EODHD raw archive from different angles:

* ``scripts/eodhd_archive.py`` **writes** it (and its ``inventory()`` reports how much
  has been banked and today's credit spend);
* ``quant data-contracts`` shows each dataset's **declaration** (offline);
* ``scripts/data_contract_scan.py`` samples one real file per contract and checks the
  **data** against that declaration (schema/coverage/freshness of the rows).

This module adds the missing operational half: a periodic audit of the archiver's own
bookkeeping — ``_state/{manifest.jsonl, done.txt, failures.jsonl}`` — against the
declared contracts, plus *cheap, safe, idempotent* repairs. It answers the questions a
cron job must answer without a human: is each axis being refreshed within its freshness
SLA, are fetches failing, did a parquet land zero-byte or vanish, does ``done.txt`` still
agree with ``manifest.jsonl``, and — where the fix is obviously safe — it applies it
(delete a corrupt parquet and clear its checkpoint so the next archive run re-fetches it)
or, when unsure, records a repair worklist and flags the problem instead.

The check primitive is the shared :class:`~quant.data.quality.Check` / :class:`Severity`
vocabulary, so an archive verdict reads exactly like a data-quality or contract verdict.
A ``FAIL`` check is **CRITICAL** (real data loss / corruption); ``WARN`` is a soft signal
(stale axis, recorded failures, coverage drift) that the natively-incremental archiver
will usually clear on its next run.

Design constraints mirror the archiver: it must be **safe off-fornax** (no ``_state`` →
a degraded, non-critical report, never a crash) and it must **never mass-delete** — the
number of destructive repairs in one run is capped, and beyond the cap it refuses and
flags for manual review.

Entry point: :func:`run_health_check`. The ``quant eodhd-health`` CLI command and
``scripts/eodhd_health.py`` (the cron entry) are thin wrappers over it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from loguru import logger

from quant.data.contract import Contract, load_catalog
from quant.data.quality import Check, Severity

# A contract's on-disk zone (first segment of its ``path``) vs the manifest/done key
# prefix the archiver stamps for that zone. Identity for most zones; the symbol lists
# are written under ``symbol_lists/`` but checkpointed under ``list/`` keys.
_ZONE_KEY_ALIAS = {"symbol_lists": "list"}

# Default ceiling on destructive repairs (parquet deletes) in one run — a blown
# archive should page a human, never be silently mass-deleted by a cron job.
_DEFAULT_MAX_REPAIRS = 50


def _worst(checks: list[Check]) -> Severity:
    """Worst severity across ``checks`` (empty → OK)."""
    if any(c.severity is Severity.FAIL for c in checks):
        return Severity.FAIL
    if any(c.severity is Severity.WARN for c in checks):
        return Severity.WARN
    return Severity.OK


@dataclass
class Repair:
    """One repair the monitor applied or suggests applying.

    ``applied`` is False in the default (dry-run) mode or when a safety cap blocked
    the action; the ``worklist`` a repair references is ``_state/repair_worklist.txt``,
    the hand-off artifact the next archive run (or an operator) consumes.
    """

    action: str  # delete_corrupt_parquet / clear_done_key / requeue_failed_key / write_worklist
    target: str  # the file path or checkpoint key acted on
    reason: str
    applied: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "target": self.target,
            "reason": self.reason,
            "applied": self.applied,
        }


@dataclass
class AxisHealth:
    """Health of one materialized axis (one contract) in the archive."""

    axis_id: str  # contract id, e.g. "us.eod"
    zone: str  # on-disk zone dir, e.g. "eod"
    verdict: Severity
    n_manifested: int  # manifest lines stamped for this axis
    n_files: int  # files present on disk under the zone
    last_fetched_at: str | None
    lag_days: int | None
    sla_days: int | None
    checks: list[Check] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "axis_id": self.axis_id,
            "zone": self.zone,
            "verdict": self.verdict.value,
            "n_manifested": self.n_manifested,
            "n_files": self.n_files,
            "last_fetched_at": self.last_fetched_at,
            "lag_days": self.lag_days,
            "sla_days": self.sla_days,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
                for c in self.checks
            ],
        }


@dataclass
class ArchiveHealthReport:
    """Full snapshot: per-axis verdicts, failure summary, repairs, top-level checks."""

    root: str
    as_of: str
    source: str
    degraded: bool  # no _state at root (off-fornax / fresh) — nothing to audit
    axes: list[AxisHealth]
    checks: list[Check]  # archive-wide checks (failures summary, done/manifest divergence)
    repairs: list[Repair]

    @property
    def _all_checks(self) -> list[Check]:
        out: list[Check] = list(self.checks)
        for a in self.axes:
            out.extend(a.checks)
        return out

    @property
    def worst(self) -> Severity:
        return _worst(self._all_checks)

    @property
    def ok(self) -> bool:
        """True when no CRITICAL (FAIL) check fired — WARNs are allowed."""
        return self.worst is not Severity.FAIL

    @property
    def critical(self) -> bool:
        """A CRITICAL problem is present — the CLI/cron entry exits non-zero."""
        return self.worst is Severity.FAIL

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "as_of": self.as_of,
            "source": self.source,
            "degraded": self.degraded,
            "worst": self.worst.value,
            "critical": self.critical,
            "axes": [a.to_dict() for a in self.axes],
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
                for c in self.checks
            ],
            "repairs": [r.to_dict() for r in self.repairs],
        }

    def format(self) -> str:
        """Human summary — one head line, one line per axis, plus repairs/failures."""
        glyph = {Severity.OK: "✓", Severity.WARN: "⚠", Severity.FAIL: "✗"}
        if self.degraded:
            return (
                f"ArchiveHealthReport[{self.source}] DEGRADED — no _state under {self.root} "
                "(off-fornax or fresh archive); nothing to audit"
            )
        head = (
            f"ArchiveHealthReport[{self.source}] {self.worst.value.upper()} — "
            f"{len(self.axes)} axes, asof {self.as_of}"
        )
        width = max((len(a.axis_id) for a in self.axes), default=0)
        lines = [head]
        for a in self.axes:
            lag = f"lag {a.lag_days}d/SLA {a.sla_days}d" if a.sla_days is not None else "frozen"
            first = next(
                (c.message for c in a.checks if c.severity is not Severity.OK), "all checks OK"
            )
            lines.append(
                f"  {glyph[a.verdict]} {a.axis_id:<{width}}  {a.n_files:>7d} files  "
                f"{lag:<20}  {first}"
            )
        for c in self.checks:
            if c.severity is not Severity.OK:
                lines.append(f"  {glyph[c.severity]} {c.name}: {c.message}")
        applied = sum(1 for r in self.repairs if r.applied)
        if self.repairs:
            lines.append(f"  repairs: {applied} applied / {len(self.repairs) - applied} suggested")
        return "\n".join(lines)


# --------------------------------------------------------------------------- state I/O


@dataclass
class _ManifestScan:
    """Aggregates one streaming pass over ``manifest.jsonl``."""

    last_fetched: dict[str, datetime] = field(default_factory=dict)  # key-prefix -> max fetched_at
    n_by_prefix: dict[str, int] = field(default_factory=dict)  # key-prefix -> line count
    path_meta: dict[str, tuple[int, str]] = field(default_factory=dict)  # path -> (count, key)
    keys: set[str] = field(default_factory=set)  # every manifest key (for divergence)


def _parse_dt(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _scan_manifest(path: Path) -> _ManifestScan:
    """Single streaming pass over ``manifest.jsonl`` (one JSON object per line).

    Malformed lines are skipped (a monitor must survive a partially-flushed file). The
    ``count`` a fetch banked is stamped as ``rows`` (eod/intraday) or ``count`` (lists/
    events/sentiments); either is read as the row count for the integrity check.
    """
    scan = _ManifestScan()
    if not path.exists():
        return scan
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = str(rec.get("key", ""))
            if not key:
                continue
            prefix = key.split("/", 1)[0]
            scan.keys.add(key)
            scan.n_by_prefix[prefix] = scan.n_by_prefix.get(prefix, 0) + 1
            fetched = _parse_dt(rec.get("fetched_at"))
            if fetched is not None:
                prev = scan.last_fetched.get(prefix)
                if prev is None or fetched > prev:
                    scan.last_fetched[prefix] = fetched
            rel_path = rec.get("path")
            if rel_path:
                count = int(rec.get("rows", rec.get("count", 0)) or 0)
                scan.path_meta[str(rel_path)] = (count, key)  # last occurrence wins
    return scan


def _read_done(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return set(path.read_text(encoding="utf-8").split())


def _read_failures(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


# ----------------------------------------------------------------------------- checks


def _freshness_check(contract: Contract, last: datetime | None, asof: datetime) -> Check:
    """Latest ``fetched_at`` for the axis vs the contract's ``freshness_sla_days``.

    ``freshness_sla_days is None`` marks a frozen/static axis — its checkpoint is not
    expected to refresh, so freshness is not applicable (OK). A rolling axis with no
    manifest entry at all is STALE-unknown (WARN): silence would read as healthy.
    """
    sla = contract.freshness_sla_days
    if sla is None:
        return Check("freshness", Severity.OK, "frozen axis (no freshness SLA)", {})
    if last is None:
        return Check(
            "freshness",
            Severity.WARN,
            "no manifest entry for axis — never fetched or manifest lost",
            {"sla_days": sla},
        )
    lag = (asof - last).days
    detail = {"lag_days": lag, "sla_days": sla, "last_fetched_at": last.isoformat()}
    if lag > sla:
        return Check(
            "freshness",
            Severity.WARN,
            f"last fetch {last.date()} lags asof {asof.date()} by {lag}d > SLA {sla}d — STALE",
            detail,
        )
    return Check("freshness", Severity.OK, f"last fetch {last.date()}, lag {lag}d ≤ {sla}d", detail)


@dataclass
class _IntegrityFinding:
    """A file the manifest says exists but doesn't, or that is empty/corrupt."""

    rel_path: str
    key: str
    kind: str  # missing / empty / corrupt
    deletable: bool  # a present-but-broken file we may remove to force a re-fetch


def _integrity_findings(
    root: Path,
    source: str,
    zone: str,
    scan: _ManifestScan,
    done: set[str],
    *,
    deep: bool,
    sample_parquet: int,
) -> list[_IntegrityFinding]:
    """Manifested files that are missing, zero-byte, or (in ``deep`` mode) unreadable.

    Existence + size are checked for every manifested file with a positive row count
    (cheap ``stat``). Parquet *readability* is expensive, so it is only exercised in
    ``deep`` mode, and then only over the first ``sample_parquet`` files of the zone —
    a bounded cost suitable for an hourly cron. A zero-byte or unreadable parquet is
    ``deletable`` (removing it makes the natively-incremental archiver re-fetch); a
    missing file is not deletable, only its checkpoint can be cleared.

    A missing file counts as a hole **only while its checkpoint is still in ``done``** —
    a file we deliberately deleted-and-cleared for re-fetch (or one queued but not yet
    fetched) is expected-absent, not a critical loss, so the monitor stays idempotent
    and does not re-alarm every run until the archive loop restores it.
    """
    findings: list[_IntegrityFinding] = []
    prefix = f"raw/{source}/{zone}/"  # manifest paths are root-relative posix strings
    items = [(p, m) for p, m in scan.path_meta.items() if p.startswith(prefix)]
    read_budget = sample_parquet
    for rel_path, (count, key) in items:
        if count <= 0:
            continue  # a no-data fetch legitimately banked no file
        full = root / rel_path
        if not full.exists():
            if key in done:  # done says fetched but the file is gone → genuine hole
                findings.append(_IntegrityFinding(rel_path, key, "missing", deletable=False))
            continue
        try:
            size = full.stat().st_size
        except OSError:
            if key in done:
                findings.append(_IntegrityFinding(rel_path, key, "missing", deletable=False))
            continue
        if size == 0:
            findings.append(_IntegrityFinding(rel_path, key, "empty", deletable=True))
            continue
        if deep and rel_path.endswith(".parquet") and read_budget > 0:
            read_budget -= 1
            try:
                pd.read_parquet(full)
            except Exception:
                findings.append(_IntegrityFinding(rel_path, key, "corrupt", deletable=True))
    return findings


def _integrity_check(findings: list[_IntegrityFinding]) -> Check:
    if not findings:
        return Check("integrity", Severity.OK, "all manifested files present and non-empty", {})
    by_kind: dict[str, int] = {}
    for f in findings:
        by_kind[f.kind] = by_kind.get(f.kind, 0) + 1
    examples = [f"{f.rel_path} ({f.kind})" for f in findings[:5]]
    return Check(
        "integrity",
        Severity.FAIL,
        f"{len(findings)} manifested files broken: "
        + ", ".join(f"{n} {k}" for k, n in sorted(by_kind.items()))
        + f" — e.g. {examples}",
        {"by_kind": by_kind, "examples": examples},
    )


def _coverage_check(zone: str, n_files: int, n_manifested: int) -> Check:
    """On-disk file count vs distinct manifested keys — an upper-bound drift signal.

    Fewer files on disk than the manifest recorded means files were removed out-of-band
    (or a partition never landed); more is normal (multiple refresh lines per file). Per
    the capacity philosophy this is a WARN report, never a kill gate.
    """
    if n_manifested == 0:
        return Check("coverage", Severity.OK, "no manifest entries for axis yet", {})
    detail = {"n_files": n_files, "n_manifested": n_manifested}
    if n_files < 0.9 * n_manifested and (n_manifested - n_files) > 5:
        return Check(
            "coverage",
            Severity.WARN,
            f"{n_files} files on disk << {n_manifested} manifested for `{zone}` — "
            "files removed out-of-band or partitions missing",
            detail,
        )
    return Check("coverage", Severity.OK, f"{n_files} files ≈ {n_manifested} manifested", detail)


def _failures_check(failures: list[dict[str, Any]]) -> Check:
    """Surface ``failures.jsonl`` — counts by key-prefix + example errors."""
    if not failures:
        return Check("failures", Severity.OK, "no recorded fetch failures", {})
    by_prefix: dict[str, int] = {}
    for rec in failures:
        prefix = str(rec.get("key", "")).split("/", 1)[0] or "?"
        by_prefix[prefix] = by_prefix.get(prefix, 0) + 1
    examples = [f"{rec.get('key', '?')}: {rec.get('error', '?')}" for rec in failures[:3]]
    return Check(
        "failures",
        Severity.WARN,
        f"{len(failures)} recorded fetch failures "
        + ", ".join(f"{n}x{p}" for p, n in sorted(by_prefix.items()))
        + f" — e.g. {examples}",
        {"count": len(failures), "by_prefix": by_prefix, "examples": examples},
    )


def _divergence_check(done: set[str], manifest_keys: set[str]) -> Check:
    """``done.txt`` vs ``manifest.jsonl`` — every done key should be manifested.

    The archiver writes the manifest line then the done key under one lock, so a done
    key with no manifest line (or vice-versa) means a truncated/rebuilt state file. A
    soft signal (WARN): the sets self-heal on the next archive run.
    """
    done_only = done - manifest_keys
    manifest_only = manifest_keys - done
    if not done_only and not manifest_only:
        return Check("state_divergence", Severity.OK, "done.txt agrees with manifest.jsonl", {})
    return Check(
        "state_divergence",
        Severity.WARN,
        f"{len(done_only)} done keys not in manifest, {len(manifest_only)} manifest keys not done",
        {
            "done_not_manifest": sorted(done_only)[:5],
            "manifest_not_done": sorted(manifest_only)[:5],
        },
    )


# ---------------------------------------------------------------------------- repairs


def _clear_done_keys(done_path: Path, keys: set[str]) -> None:
    """Rewrite ``done.txt`` without ``keys`` (atomic: write tmp, then replace).

    Removing a checkpoint key is how the natively-incremental archiver is told to
    re-fetch that item on its next run — the cheap, idempotent alternative to any
    vendor call from the monitor itself.
    """
    remaining = [k for k in done_path.read_text(encoding="utf-8").split() if k not in keys]
    tmp = done_path.with_suffix(".txt.tmp")
    tmp.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")
    os.replace(tmp, done_path)


def _append_worklist(worklist_path: Path, entries: list[tuple[str, str]]) -> int:
    """Append ``(key, reason)`` lines to the repair worklist, de-duplicated. Returns new lines."""
    existing: set[str] = set()
    if worklist_path.exists():
        existing = {
            line.split("\t", 1)[0]
            for line in worklist_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    new = [(k, r) for k, r in entries if k not in existing]
    if new:
        with worklist_path.open("a", encoding="utf-8") as fh:
            for k, r in new:
                fh.write(f"{k}\t{r}\n")
    return len(new)


def _apply_repairs(
    root: Path,
    state: Path,
    findings: list[_IntegrityFinding],
    failures: list[dict[str, Any]],
    *,
    apply: bool,
    max_repairs: int,
) -> tuple[list[Repair], list[Check]]:
    """Plan (and, when ``apply``, perform) the cheap safe repairs. Never mass-deletes.

    Deletable broken files (empty/corrupt) → delete + clear their checkpoint so the
    archiver re-fetches. Missing files → clear checkpoint only. Recorded failures →
    a worklist entry (failed keys are already absent from ``done.txt``, so the next
    archive run retries them; the worklist is the visibility artifact). If the number
    of destructive deletes exceeds ``max_repairs`` the run refuses to delete anything
    and raises a CRITICAL check for manual review.
    """
    repairs: list[Repair] = []
    extra_checks: list[Check] = []
    deletable = [f for f in findings if f.deletable]
    over_cap = apply and len(deletable) > max_repairs
    if over_cap:
        extra_checks.append(
            Check(
                "repair_cap",
                Severity.FAIL,
                f"{len(deletable)} corrupt files exceeds max_repairs={max_repairs} — "
                "refusing to mass-delete; manual review required",
                {"n_deletable": len(deletable), "max_repairs": max_repairs},
            )
        )

    keys_to_clear: set[str] = set()
    for f in findings:
        if f.deletable and not over_cap:
            full = root / f.rel_path
            applied = False
            if apply:
                try:
                    full.unlink()
                    applied = True
                    logger.info(f"[eodhd-health] deleted {f.kind} parquet {f.rel_path}")
                except OSError as exc:
                    logger.warning(f"[eodhd-health] failed to delete {f.rel_path}: {exc}")
            repairs.append(Repair("delete_corrupt_parquet", f.rel_path, f"{f.kind} file", applied))
            key_applied = apply and applied
            repairs.append(Repair("clear_done_key", f.key, f"re-fetch after {f.kind}", key_applied))
            if key_applied:
                keys_to_clear.add(f.key)
        elif f.kind == "missing":
            key_applied = False
            if apply:
                keys_to_clear.add(f.key)
                key_applied = True
                logger.info(f"[eodhd-health] clearing checkpoint for missing {f.rel_path}")
            repairs.append(Repair("clear_done_key", f.key, "re-fetch missing file", key_applied))

    done_path = state / "done.txt"
    if apply and keys_to_clear and done_path.exists():
        _clear_done_keys(done_path, keys_to_clear)

    if failures:
        entries = [
            (str(rec.get("key", "")), str(rec.get("error", "?")))
            for rec in failures
            if rec.get("key")
        ]
        n_new = 0
        if apply and entries:
            n_new = _append_worklist(state / "repair_worklist.txt", entries)
            logger.info(f"[eodhd-health] wrote {n_new} entries to repair_worklist.txt")
        repairs.append(
            Repair(
                "requeue_failed_key",
                f"{len(entries)} failed keys",
                "worklist for next archive run",
                applied=bool(apply and n_new),
            )
        )
    return repairs, extra_checks


# ------------------------------------------------------------------------------ entry


def run_health_check(
    root: str | Path,
    *,
    source: str = "eodhd",
    contracts_dir: str | Path | None = None,
    asof: datetime | str | None = None,
    apply_repairs: bool = False,
    deep: bool = False,
    sample_parquet: int = 128,
    max_repairs: int = _DEFAULT_MAX_REPAIRS,
) -> ArchiveHealthReport:
    """Audit an EODHD archive ``root`` against its declared contracts, and repair cheaply.

    ``root`` is the data-lake root (the parent of ``raw/<source>/`` and ``_state/``, e.g.
    ``~/workspace/zc/data_lake`` on fornax). Drives entirely off the contracts whose
    ``source`` matches — for each, it maps the contract's zone to the manifest key prefix,
    then runs freshness / integrity / coverage checks and, archive-wide, a failures
    summary and a done↔manifest divergence check.

    ``apply_repairs`` turns the default dry-run (repairs *suggested*) into applying the
    safe ones (delete empty/corrupt parquet, clear their checkpoints, write a failed-key
    worklist), never exceeding ``max_repairs`` destructive deletes. ``deep`` additionally
    opens up to ``sample_parquet`` parquet files per zone to catch non-empty corruption.

    Safe off-fornax: when ``root/_state`` is absent the report is ``degraded`` (nothing to
    audit) and non-critical, so a CI/local invocation never crashes or exits non-zero.
    """
    root = Path(root)
    state = root / "_state"
    asof_dt = (_parse_dt(asof) if asof is not None else None) or datetime.now(tz=UTC)
    as_of_str = asof_dt.isoformat(timespec="seconds")

    catalog = load_catalog(contracts_dir)
    contracts = {cid: c for cid, c in catalog.items() if c.source == source}

    if not state.exists():
        logger.info(f"[eodhd-health] no _state under {root} — degraded (off-fornax or fresh)")
        return ArchiveHealthReport(
            root=str(root),
            as_of=as_of_str,
            source=source,
            degraded=True,
            axes=[],
            checks=[Check("state", Severity.OK, "no _state — degraded, nothing to audit", {})],
            repairs=[],
        )

    scan = _scan_manifest(state / "manifest.jsonl")
    done = _read_done(state / "done.txt")
    failures = _read_failures(state / "failures.jsonl")

    axes: list[AxisHealth] = []
    all_findings: list[_IntegrityFinding] = []
    for cid, contract in sorted(contracts.items()):
        zone = contract.path.split("/", 1)[0]
        prefix = _ZONE_KEY_ALIAS.get(zone, zone)
        last = scan.last_fetched.get(prefix)
        n_manifested = scan.n_by_prefix.get(prefix, 0)
        zone_dir = root / "raw" / source / zone
        n_files = sum(1 for p in zone_dir.rglob("*") if p.is_file()) if zone_dir.exists() else 0
        findings = _integrity_findings(
            root, source, zone, scan, done, deep=deep, sample_parquet=sample_parquet
        )
        all_findings.extend(findings)
        checks = [
            _freshness_check(contract, last, asof_dt),
            _integrity_check(findings),
            _coverage_check(zone, n_files, n_manifested),
        ]
        axes.append(
            AxisHealth(
                axis_id=cid,
                zone=zone,
                verdict=_worst(checks),
                n_manifested=n_manifested,
                n_files=n_files,
                last_fetched_at=last.isoformat() if last else None,
                lag_days=(asof_dt - last).days if last else None,
                sla_days=contract.freshness_sla_days,
                checks=checks,
            )
        )

    repairs, repair_checks = _apply_repairs(
        root, state, all_findings, failures, apply=apply_repairs, max_repairs=max_repairs
    )
    top_checks = [
        _failures_check(failures),
        _divergence_check(done, scan.keys),
        *repair_checks,
    ]

    report = ArchiveHealthReport(
        root=str(root),
        as_of=as_of_str,
        source=source,
        degraded=False,
        axes=axes,
        checks=top_checks,
        repairs=repairs,
    )
    logger.info(
        f"[eodhd-health] {source} {report.worst.value.upper()} — {len(axes)} axes, "
        f"{sum(1 for r in repairs if r.applied)} repairs applied"
    )
    return report
