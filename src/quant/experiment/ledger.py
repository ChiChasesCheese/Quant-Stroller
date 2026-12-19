"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query.

Where the ledger LIVES is a domain decision, not a caller's free choice (ADR-0009 / qs-ldg):

* the **canonical ledger** is the single source of truth for verdicts AND the base for the
  cumulative multiple-testing charge. It lives OUTSIDE any git worktree (``$QUANT_LEDGER``,
  default ``~/.quant/ledger``) so every worktree and session on a machine shares one history
  and ``git clean`` can never wipe it;
* a **scratch ledger** is a throwaway root in the same format (a sandbox sweep, a CI tmp dir).

Both used to be a bare ``root: Path``, so a run could silently land outside the canonical
history — and because :func:`family_history` derives the honest cumulative trials count from
that history, a fragmented ledger SILENTLY UNDER-CHARGES the Deflated Sharpe (the qs-ctdi
disaster class, re-entering through storage topology). :class:`LedgerRoot` makes the two
sayable and the write path stamps which one produced each row; the never-lenient rule in
:func:`family_history` reads the canonical prior even when writing to scratch.

The write model itself is unchanged (ADR-0004): immutable parquet-per-run + atomic
``os.replace`` = lock-free parallel writes. The git repo keeps only a DERIVED single-file
snapshot for cloud-side read-only consumers (web console / docs build) — exactly the beads
pattern (dolt is the SoT, ``research/backlog/tickets.jsonl`` the git mirror).
"""

from __future__ import annotations

import json
import os
import time
import warnings
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, final

import duckdb
import numpy as np
import pandas as pd

from quant.experiment.family_aliases import canonical_family, names_for_family

#: Env var that overrides where the canonical ledger lives.
LEDGER_ENV = "QUANT_LEDGER"
#: Default canonical location — outside any git worktree, shared by every worktree/session.
DEFAULT_CANONICAL = Path.home() / ".quant" / "ledger"
#: The derived, git-tracked snapshot cloud consumers read (single file, union of all rows).
MIRROR_SNAPSHOT = Path("research/ledger_snapshot.parquet")

LedgerScope = Literal["canonical", "scratch"]


@final
@dataclass(frozen=True, slots=True)
class LedgerRoot:
    """WHICH ledger a run writes to — the canonical history, or a throwaway sandbox.

    A bare ``Path`` cannot say this, which is how runs silently landed outside the canonical
    history and left the cumulative DSR charge under-counted. Construct with
    :meth:`canonical` (the shared source of truth) or :meth:`scratch` (explicit throwaway);
    :meth:`coerce` accepts a legacy bare path and treats it as scratch — conservative by
    design, since an unknown root is exactly the case that must not be trusted as history."""

    path: Path
    scope: LedgerScope

    @classmethod
    def canonical(cls) -> LedgerRoot:
        """The one shared ledger: ``$QUANT_LEDGER`` else ``~/.quant/ledger``."""
        env = os.environ.get(LEDGER_ENV)
        return cls(Path(env).expanduser() if env else DEFAULT_CANONICAL, "canonical")

    @classmethod
    def scratch(cls, path: Path | str) -> LedgerRoot:
        """An explicit throwaway root (sandbox sweep, CI tmp dir). Its rows never silently
        become canonical history — promote them with :func:`promote_scratch`."""
        return cls(Path(path), "scratch")

    @classmethod
    def coerce(cls, root: LedgerRoot | Path | str) -> LedgerRoot:
        """Accept the legacy ``root: Path`` at the 200+ existing call sites. An unnamed path
        is SCRATCH: trusting an unknown directory as canonical history is the lenient
        direction, and leniency is the one thing the charge must never be."""
        return root if isinstance(root, LedgerRoot) else cls.scratch(root)


def record(row: dict[str, Any], *, root: LedgerRoot | Path | str) -> Path:
    lr = LedgerRoot.coerce(root)
    lr.path.mkdir(parents=True, exist_ok=True)
    exp_id = str(row["exp_id"])
    path = lr.path / f"{exp_id}.parquet"
    # which ledger produced this row — so "where did this verdict live?" is queryable data,
    # not a convention someone has to remember (qs-ldg).
    row = {**row, "ledger_scope": lr.scope}
    # Atomic write: to a unique temp file then os.replace. A concurrent reader
    # (family_history's load_ledger globs the whole dir) must never see a half-written
    # parquet — os.replace is atomic on POSIX, so any file that EXISTS is complete.
    # This makes the ledger safe under parallel run_queue workers (each writes its own
    # exp_id, and the rename means no partial-file reads).
    tmp = lr.path / f".{exp_id}.{os.getpid()}.tmp"
    pd.DataFrame([row]).to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path


#: Marks a row that records a multiple-testing CHARGE and nothing else (qs-2ytu.17).
CHARGE_ONLY_COLUMN = "charge_only"


def record_charge_only(
    *,
    exp_id: str,
    family: str,
    n_trials: int,
    provenance: str,
    source_script: str,
    root: LedgerRoot | Path | str,
    note: str = "",
    arm: str | None = None,
    stack: str | None = None,
    market: str | None = None,
) -> Path:
    """Record a search that is documented but whose ledger rows were lost: the charge only.

    Some searches ran and were written up, but their rows never reached canonical. One example
    is ``ipo_first_month``: 36 trials ran in an ephemeral cloud container, the rows went to a
    scratch root, and the container was then deleted. A family with zero rows reads
    ``prior=0`` in :func:`family_history`. That means the next revisit is silently
    under-charged (the qs-ctdi class).

    Re-running the search just to recover the rows is not always possible: the container,
    data snapshot or code version may be gone. Copying the published Sharpes into the
    ledger would make unverifiable metrics look like computed results. So the row carries
    the one fact the documents support, which is how many trials were run:

    * ``verdict`` is always REJECT. A charge-only row cannot claim a result, so it can never
      appear on the board as a PASS.
    * ``sharpe`` is NaN, and no gate or tearsheet column is written. ``_realized_dispersion``
      already drops non-finite Sharpes, so the row adds to the trial count without adding to
      the dispersion estimate.
    * ``n_trials_effective`` is left unset. :func:`_cumulative_trials` then sums ``n_trials``
      across the row's family spelling, so the row can only RAISE a charge.
    * ``charge_provenance`` names the document or results file the count came from, and
      ``source_script`` names the script that wrote this row. Without both, the row cannot be
      checked.

    ``tests/experiment/test_ledger_integrity.py`` exempts these rows, and only these rows, from
    its finite-Sharpe rule. It also requires each one to be REJECT, metric-free and sourced.
    """
    if int(n_trials) != n_trials or n_trials < 1:
        raise ValueError(f"a charge-only row must charge at least one trial, got {n_trials!r}")
    if not provenance.strip() or not source_script.strip():
        raise ValueError("a charge-only row must name its provenance and the script writing it")
    if arm is not None and arm not in ARMS:
        raise ValueError(f"arm must be one of {ARMS}, got {arm!r}")
    if stack is not None and stack not in STACKS:
        raise ValueError(f"stack must be one of {STACKS}, got {stack!r}")
    row: dict[str, Any] = {
        "exp_id": exp_id,
        "family": family,
        "verdict": "REJECT",
        "sharpe": float("nan"),
        "n_trials": int(n_trials),
        CHARGE_ONLY_COLUMN: True,
        "charge_provenance": provenance,
        "charge_note": note,
        "source_script": source_script,
    }
    for key, value in (("arm", arm), ("stack", stack), ("market", market)):
        if value is not None:
            row[key] = value
    return record(row, root=root)


# gate_vault_factor / screen_pool name a factor-derived run's family ``vault_<family>`` and
# its exp_id ``<prefix>_<market>_<recipe id>`` (screen.py: ``f"{exp_id_prefix}_{market_short}_{rec.id}"``).
# The recipe id IS the catalog id, recoverable by dropping the first two tokens.
_VAULT_FAMILY_PREFIX = "vault_"


def backfill_factor_ids(root: LedgerRoot | Path | str) -> int:
    """One-shot migration: stamp ``factor_ids`` onto historical factor-derived rows (qs-h5vb).

    Rows written before the column existed read NULL under ``union_by_name``. For the
    ``vault_*`` rows the producer encoded the catalog id in ``exp_id`` — so it is recovered,
    not guessed. Every other row gates a strategy and has no single factor to name; those
    are left untouched, because inventing an id from a family name would be exactly the false
    match the shared key exists to replace (acceptance ③: honest empty beats a guess).

    Never overwrites a row that already carries ``factor_ids`` — a live producer's stamp is
    the truth — and is therefore idempotent: a second run over a migrated ledger rewrites
    nothing. Returns the number of rows rewritten. Each rewrite goes through :func:`record`,
    so it is the same atomic ``os.replace`` every producer uses and the row keeps its
    ``ledger_scope``.

    Measured on the canonical ledger (454 rows, 58 ``vault_*``): 48 recover an id that exists
    in the catalog. Those 48 were ALREADY matched by ``join_ledger_status``'s ``vault_`` prefix
    fallback, so this migration adds no new matches today; its value is making the key
    explicit data rather than a naming convention the join has to keep knowing about."""
    lr = LedgerRoot.coerce(root)
    if not lr.path.is_dir():
        return 0
    rewritten = 0
    for path in sorted(lr.path.glob("*.parquet")):
        frame = pd.read_parquet(path)
        if frame.empty:
            continue
        row = frame.iloc[0].to_dict()
        existing = row.get("factor_ids")
        is_missing = existing is None or (isinstance(existing, float) and np.isnan(existing))
        if not is_missing and len(list(existing)) > 0:
            continue  # a producer already said what this run was built from
        family = str(row.get("family", ""))
        if not family.startswith(_VAULT_FAMILY_PREFIX):
            continue
        parts = str(row["exp_id"]).split("_", 2)
        if len(parts) < 3 or not parts[2]:
            continue  # not in the <prefix>_<market>_<id> shape; leave it honest
        row["factor_ids"] = [parts[2]]
        # record() stamps ledger_scope from the root it is given; re-stamping with the SAME
        # root keeps the row's scope, which is what a migration must do.
        record(row, root=lr)
        rewritten += 1
    return rewritten


#: Whole-directory read attempts before degrading to file-by-file. ADR-0004's write model is
#: lock-free (immutable parquet + atomic ``os.replace``), so a read that collides with a burst
#: of writes is TRANSIENT: three research scripts appending to the canonical ledger in parallel
#: made duckdb raise ``TProtocolException``, and re-reading the same directory serially was
#: clean — no file was ever corrupt. A retry is the honest response to a race.
_GLOB_READ_ATTEMPTS = 3
_GLOB_READ_BACKOFF_S = 0.05


class LedgerReadDegraded(UserWarning):
    """A ledger file could not be read, so the returned history is INCOMPLETE.

    Only a **display** reader ever sees this: tolerance is opt-in per call site
    (``load_ledger(..., tolerate_unreadable=True)``), because a silently dropped row is a
    silently under-charged Deflated Sharpe — the qs-ctdi disaster class re-entering through a
    read error. Where the rows become a number someone is charged for (:func:`family_history`)
    or a file someone else will read as history (``scripts/refresh_ledger_mirror.py``), the
    default stands and the read raises instead."""


def _read_parquet_union(target: str | list[str]) -> pd.DataFrame:
    # union_by_name tolerates schema evolution across runs: gate columns vary (e.g. the
    # optional trade_mode gate only exists when an experiment named a market), and a row
    # missing a column reads as NULL instead of failing the whole load.
    #
    # Parameter-bound (not f-string) so a *list* of files reads through the exact same duckdb
    # path as a glob. That is not cosmetic: duckdb unions the schema itself, whereas stitching
    # per-file frames with ``pd.concat`` up-casts (``n_trials_effective`` Int64 -> float64,
    # ``realized_beta_eligible`` boolean -> object). The degraded read must not hand its caller
    # differently-typed columns from the healthy one.
    #
    # ``sql()`` (a relation), not ``execute()``: FastAPI runs sync endpoints in a threadpool, so
    # two /reports/* requests can land here at once on duckdb's shared default connection —
    # ``execute`` parks its result there, where a concurrent call can take it.
    return duckdb.sql("SELECT * FROM read_parquet($1, union_by_name=true)", params=[target]).df()


def _read_file_by_file(root: Path, files: list[Path]) -> pd.DataFrame:
    """Read every file that *can* be read, naming the ones that cannot. See ``tolerate_unreadable``.

    Two passes on purpose: the first probes each file in isolation to find the bad ones, the
    second re-reads the survivors in ONE duckdb call so the result is the frame the healthy
    glob would have produced — schema unioned by duckdb, not by ``pd.concat``, which up-casts
    (``n_trials_effective`` Int64 -> float64). Measured on the 478-file canonical ledger
    (median of 3): 0.103s healthy glob vs 0.517s for both passes, and ``DataFrame.equals``
    True between them with zero dtype differences. The extra read is only ever paid on a
    directory that is already broken, and a display path that silently changes column types is
    its own bug.

    Note the standing cost this leaves behind, honestly: while a file stays unreadable, every
    subsequent tolerant read pays three failing globs + 100ms of backoff before getting here.
    That is deliberate — the retry is what absorbs the transient race — but it means a
    persistently broken file degrades the whole read path until an operator removes it.
    """
    readable: list[str] = []
    skipped: list[str] = []
    for f in files:
        try:
            _read_parquet_union(str(f))  # probe only — the survivors are re-read together
        except (duckdb.Error, OSError) as exc:
            skipped.append(f"{f.name} ({type(exc).__name__})")
        else:
            readable.append(str(f))
    if skipped:
        warnings.warn(
            f"{len(skipped)} of {len(files)} ledger file(s) unreadable in {root} — the history "
            f"returned is INCOMPLETE, so any multiple-testing charge derived from it is an "
            f"UNDER-charge: " + ", ".join(skipped),
            LedgerReadDegraded,
            stacklevel=3,
        )
    return _read_parquet_union(readable) if readable else pd.DataFrame()


def load_ledger(
    root: LedgerRoot | Path | str, *, tolerate_unreadable: bool = False
) -> pd.DataFrame:
    """Read a ledger. Accepts a directory of per-run parquets (the live write model) OR a
    single snapshot file (the git mirror cloud consumers read) — same rows either way.

    **A transient race is absorbed; a broken file is not** (qs-e1nu.23). ADR-0004 buys
    lock-free parallel writes and the price is paid here, on the read side, where a directory
    three processes are appending to is a moving target: three research scripts writing the
    canonical ledger in parallel made duckdb raise ``TProtocolException``, and re-reading the
    same directory serially was clean. That symptom is a race, so the directory read simply
    retries :data:`_GLOB_READ_ATTEMPTS` times — which is the whole production fix, and it
    applies to *every* caller including the billing path.

    ``tolerate_unreadable`` decides only what happens when the read fails **persistently**,
    i.e. exactly when a file really is unreadable:

    * ``False`` (default) — raise. Every row missing from a persistently broken directory is a
      trial nobody is charged for, so the callers that turn rows into a *number*
      (:func:`family_history` -> ``finish_experiment``'s Deflated Sharpe) or into a *file
      others will read as history* (``scripts/refresh_ledger_mirror.py``, which would otherwise
      commit a truncated mirror as the cloud SoT) must fail loudly instead. This is also what
      this function did before the option existed.
    * ``True`` — read file by file, skip what cannot be read, and NAME every dropped file in a
      :class:`LedgerReadDegraded` warning. For display seams only (``quant scoreboard``, the web
      console, the docs build): one bad byte must not blank a whole page, and none of them
      charge anybody for what they render.

    The asymmetry is the point. A degraded read is a *smaller* history, and smaller is the
    lenient direction for a multiple-testing charge — the one direction this module must never
    take quietly.
    """
    p = LedgerRoot.coerce(root).path
    if p.is_file():  # the derived single-file mirror (research/ledger_snapshot.parquet)
        # Nothing to degrade to: skipping the only file returns an EMPTY history, which reads
        # as "no search ever happened" — strictly worse than raising, for both kinds of caller.
        return _read_parquet_union(str(p))
    files = sorted(Path(p).glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    glob = str(Path(p) / "*.parquet")
    for attempt in range(_GLOB_READ_ATTEMPTS):
        try:
            return _read_parquet_union(glob)
        except (duckdb.Error, OSError):
            if attempt + 1 >= _GLOB_READ_ATTEMPTS:
                if not tolerate_unreadable:
                    raise
                break
            time.sleep(_GLOB_READ_BACKOFF_S)
    return _read_file_by_file(p, files)


def readable_ledger() -> LedgerRoot | Path:
    """Where a READ-ONLY consumer (web console, docs build, scoreboard) should read from.

    One seam, three grounds, in order: the canonical ledger when this machine has one; else
    the git-tracked snapshot (the cloud case — CI and the docs build have a repo but no
    ``~/``); else the legacy in-repo directory, so a checkout made before the migration still
    renders. Readers must never care which one answered."""
    canonical = LedgerRoot.canonical()
    if canonical.path.exists() and any(canonical.path.glob("*.parquet")):
        return canonical
    if MIRROR_SNAPSHOT.exists():
        return MIRROR_SNAPSHOT
    return Path("research/ledger")


def promote_scratch(src: LedgerRoot | Path | str, *, dst: LedgerRoot | None = None) -> int:
    """Copy a scratch ledger's rows into the canonical history; returns the number added.

    The explicit, auditable way a sandbox sweep's multiple-testing charge becomes visible to
    future runs. Safe by construction: rows are immutable files named by ``exp_id``, so this
    is a copy with no merge semantics, and re-running is idempotent (an ``exp_id`` already in
    canonical is left alone rather than double-counted)."""
    import shutil

    source = LedgerRoot.coerce(src).path
    target = (dst or LedgerRoot.canonical()).path
    target.mkdir(parents=True, exist_ok=True)
    added = 0
    for f in sorted(source.glob("*.parquet")):
        out = target / f.name
        if out.exists():
            continue
        tmp = target / f".{f.stem}.{os.getpid()}.promote.tmp"
        shutil.copyfile(f, tmp)
        os.replace(tmp, out)
        added += 1
    return added


@final
@dataclass(frozen=True, slots=True)
class UnpromotedCharge:
    """A search that happened in a scratch ledger and never reached the canonical history."""

    family: str
    exp_id: str
    n_trials: int
    root: Path

    def __str__(self) -> str:
        return f"{self.family}/{self.exp_id}: {self.n_trials} trials unpromoted (in {self.root})"


def unpromoted_charges(
    roots: Iterable[LedgerRoot | Path | str], *, canonical: LedgerRoot | None = None
) -> list[UnpromotedCharge]:
    """Rows sitting in a scratch ledger that canonical has never seen — the silent under-charge.

    :func:`promote_scratch` is deliberately explicit: a sandbox sweep's rows never become shared
    history by accident. That decision is sound and this function does not undo it. What it fixes
    is the other half — **forgetting to promote produces no signal at all**. Pod H's 45 searches
    lived only in a pod-local ledger, so the next run on that family read ``prior=0`` and got a
    normal-looking PASS standing on a bar that was too low.

    The asymmetry is the whole reason this exists: over-charging is loud (nothing passes, so you
    investigate), under-charging is silent. So the omission is turned into something a CI gate can
    fail on, rather than something a person has to remember.

    Reporting is at ROW level, not family level, because :func:`promote_scratch` copies by
    ``exp_id`` and is idempotent — "this family is short some rows" does not tell you which.
    """
    canon = canonical or LedgerRoot.canonical()
    known = set(load_ledger(canon).get("exp_id", pd.Series(dtype=str)).astype(str))
    out: list[UnpromotedCharge] = []
    for raw in roots:
        lr = LedgerRoot.coerce(raw)
        if lr.path == canon.path:  # canonical does not owe itself a charge
            continue
        rows = load_ledger(lr)
        if rows.empty or "exp_id" not in rows.columns:
            continue
        for _, r in rows.iterrows():
            exp_id = str(r["exp_id"])
            if exp_id in known:
                continue
            trials = r.get("n_trials")
            out.append(
                UnpromotedCharge(
                    family=str(r.get("family", "")),
                    exp_id=exp_id,
                    n_trials=int(trials) if pd.notna(trials) else 0,
                    root=lr.path,
                )
            )
    return out


@final
@dataclass(frozen=True, slots=True)
class PodVerdictGap:
    """A pod that produced a verdict whose multiple-testing charge cannot be traced."""

    pod: str
    family: str | None
    reason: str

    def __str__(self) -> str:
        return f"{self.pod} ({self.family or 'family undeclared'}): {self.reason}"


#: Substrings that, appearing in a top-level results key, mean a gated run produced a verdict.
#: Matched as substrings rather than exact keys because pods name theirs differently
#: (``verdict_gates`` / ``headline_verdict_gates`` / ``verdict_gates_residual_long``), and an
#: exact match silently under-detects — which is the same failure class this function exists to
#: close.
_VERDICT_MARKERS = ("verdict", "gate_")


def _find_family(obj: object) -> str | None:
    """A pod's family, wherever its results JSON happens to nest it."""
    if isinstance(obj, dict):
        fam = obj.get("family")
        if isinstance(fam, str) and fam:
            return fam
        for v in obj.values():
            found = _find_family(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj[:5]:  # results arrays are homogeneous; scanning all of them buys nothing
            found = _find_family(v)
            if found:
                return found
    return None


#: Pre-existing debt, measured 2026-08-01. Each entry is a pod that reached a verdict whose
#: multiple-testing charge was never recorded — real searches nobody paid for. Listed so the gate
#: can be green today while the debt stays visible; the list may only SHRINK, and
#: :func:`pod_verdicts_without_ledger` reports any entry that has since been fixed.
LEGACY_UNCHARGED_PODS = frozenset(
    {
        "podA_cn_vrp",
        "podD_margin_flow",
        "podE_billboard_flow",
        "podF_preannounce_drift",
        "podG_shareholder_count",
    }
)


def pod_verdicts_without_ledger(
    pods_dir: Path | str, ledger: pd.DataFrame, *, allow: Collection[str] | None = None
) -> list[PodVerdictGap]:
    """Pods that reached a verdict which the ledger cannot account for (qs-pfpf).

    :func:`unpromoted_charges` catches rows sitting in a scratch ledger canonical has not seen.
    It cannot catch the more complete failure: **no ledger was ever written**. ``margin_flow``,
    ``billboard_flow`` and ``earnings_preannouncement`` are exactly that — a pod, a results JSON,
    ``verdict_gates`` inside it, and not one row anywhere.

    The survey exposed a cause more structural than "somebody forgot": the older pods' results
    JSONs carry no ``family`` at all (just ``label`` / ``verdict_gates`` / ``headline_*``), and a
    pod's ledger directory is gitignored. **Nothing tied a pod's output to a direction**, so a
    missing charge had nothing to be missing *from*. That is why it could stay silent.

    So the check is in two parts, both reading only COMMITTED files — which is what makes it the
    one gate in this family that also works in cloud CI, where fornax's pod ledgers are invisible:

    1. a pod that reached a verdict must **declare its family**, or the search can never be
       attributed to anything;
    2. a declared family with zero ledger rows means the search happened and was never charged.

    A pod with no verdict yet (a spec, a README) owes nothing — flagging those would keep the gate
    permanently red for work in progress, and a gate that is always red is not a gate.

    ``allow`` carries pre-existing debt so the gate can be green today while the backlog stays
    visible. It may only SHRINK: an allowlisted pod that has since been fixed is itself reported,
    because a stale entry is where the next omission would hide (the same discipline as
    ``test_legacy_allowlist_only_shrinks``).
    """
    allowed = set(allow or ())
    known = set(ledger["family"].astype(str)) if "family" in ledger.columns else set()
    out: list[PodVerdictGap] = []
    for d in sorted(Path(pods_dir).iterdir()):
        if not d.is_dir():
            continue
        payloads = []
        for j in sorted(d.glob("*.json")):
            try:
                payloads.append(json.loads(j.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                continue
        has_verdict = any(
            isinstance(p, dict) and any(m in k.lower() for k in p for m in _VERDICT_MARKERS)
            for p in payloads
        )
        if not has_verdict:
            continue  # nothing has run here yet
        family = next((f for f in (_find_family(p) for p in payloads) if f), None)
        charged = family is not None and family in known
        if d.name in allowed:
            if charged:
                out.append(
                    PodVerdictGap(
                        d.name,
                        family,
                        "on the allowlist but already charged — the "
                        "allowlist may only shrink, remove this entry",
                    )
                )
            continue
        if family is None:
            out.append(
                PodVerdictGap(
                    d.name,
                    None,
                    "produced a verdict but declares no family, so its "
                    "multiple-testing charge can never be attributed",
                )
            )
        elif not charged:
            out.append(
                PodVerdictGap(
                    d.name,
                    family,
                    "produced a verdict but its family has zero ledger "
                    "rows — the search happened and was never charged",
                )
            )
    return out


def family_history(
    root: LedgerRoot | Path | str, family: str, *, exclude_exp_id: str | None = None
) -> tuple[int, float | None]:
    """Cumulative multiple-testing history for one research direction (BACKLOG: cumulative DSR).

    **Never lenient across ledgers (qs-ldg)**: when ``root`` is a SCRATCH ledger, the
    canonical history is read too and the two are combined by the same never-lenient rule.
    A sandbox sweep therefore still pays for every prior search of that direction — moving to
    a different ledger root can never buy a cheaper charge, which was the storage-topology
    hole equivalent of the qs-ctdi under-charge. (The reverse direction — making a scratch
    sweep's own charge visible to future canonical runs — is the explicit, auditable
    :func:`promote_scratch`, never implicit.)

    Returns ``(prior_trials, realized_sr_std)`` over every ledger run of ``family``:

    * ``prior_trials`` — the total N a Deflated Sharpe should be charged when the direction
      is revisited across rounds (forgetting prior sweeps makes the gate systematically too
      lenient — Bailey & López de Prado). Charge semantics live in
      :func:`_cumulative_trials`: alias lineages that accumulated independently are summed;
      rows whose ``n_trials_effective`` embedded the full alias-union at write time
      (``n_trials_effective_scope == "family-union"``) are taken by max.
    * ``realized_sr_std`` — the std of the family's recorded Sharpes, the DSR paper's
      trial-dispersion estimate; ``None`` until ≥3 runs exist (not estimable earlier).

    ``exclude_exp_id`` drops the current experiment's own (about-to-be-overwritten) row, so
    re-running one exp_id never charges itself as history.

    The reads below are deliberately **not** ``tolerate_unreadable`` (qs-e1nu.23): a skipped
    file here is a trial that stops being charged, and the shrunken N is then persisted as
    ``n_trials_effective`` by ``finish_experiment``. Crashing this run is recoverable; a
    permanently under-charged Deflated Sharpe is not.
    """
    lr = LedgerRoot.coerce(root)
    frames = [load_ledger(lr)]
    if lr.scope == "scratch":
        # never-lenient: a sandbox sweep still owes the canonical history's charge. Reading
        # a second, disjoint ledger is safe precisely because rows are immutable and keyed by
        # exp_id — de-duplicated below, so a row present in both is counted once.
        canon = LedgerRoot.canonical()
        if canon.path != lr.path and canon.path.exists():
            frames.append(load_ledger(canon))
    nonempty = [f for f in frames if not f.empty]
    if not nonempty:
        return 0, None
    ledger = nonempty[0] if len(nonempty) == 1 else pd.concat(nonempty, ignore_index=True)
    if ledger.empty or "family" not in ledger.columns:
        return 0, None
    if "exp_id" in ledger.columns:
        ledger = ledger.drop_duplicates(subset="exp_id", keep="first")
    # Alias spellings count as the same direction (qs-dgj) — no parquet rewrite.
    rows = ledger[ledger["family"].isin(names_for_family(family))]
    if exclude_exp_id is not None and "exp_id" in rows.columns:
        rows = rows[rows["exp_id"] != exclude_exp_id]
    if rows.empty:
        return 0, None
    prior = _cumulative_trials(rows)
    return prior, _realized_dispersion(rows)


#: A book that reached ruin reports mean/vol on a near-dead equity path, so its "Sharpe" is an
#: artefact of dividing by a vanishing denominator, not a measurement. No traded daily book has a
#: true Sharpe near this; anything past it is the arithmetic breaking down.
DEGENERATE_ABS_SHARPE = 10.0


def _realized_dispersion(rows: pd.DataFrame) -> float | None:
    """Std of the family's Sharpes — over MEASUREMENTS only (qs-e6wi).

    This number tells the Deflated Sharpe "how much do comparable attempts at this direction
    vary", which is only meaningful when every row is *an answer to the same question*. Pod H's
    ``long_vol`` arm hit ruin at the pessimistic cost tier and reported **-118.22**; that single
    row took the family's dispersion from ~1 to **17.577** and its benchmark to **39.30**, a bar
    nothing can ever clear. Over-charging does not merely raise the bar — it destroys the
    family's ability to distinguish anything at all.

    The exclusion is deliberately NARROW: "this is not a measurement", never "this is a different
    question". Excluding a *genuine alternative that was tried* is laundering, not repair — the
    same computation on ``cn_fut_carry`` showed that dropping its ``oi_slope`` definition
    (-1.46) would take the benchmark 1.287 -> 0.242 and flip a REJECT to a PASS. Three carry
    definitions were tried and the best was kept; that is exactly what multiple testing charges
    for. So a merely *bad* result stays in, and only a *broken* one comes out.

    Degenerate rows are still charged as trials — the search happened. Excluding them from the
    charge would fix an over-charge by creating an under-charge, which is the strictly worse
    direction (it is silent).
    """
    sharpes = pd.to_numeric(rows.get("sharpe", pd.Series(dtype=float)), errors="coerce")
    usable = np.isfinite(sharpes) & (sharpes.abs() <= DEGENERATE_ABS_SHARPE)
    if "degenerate" in rows.columns:  # the runner already knew the book was ruined
        usable &= ~rows["degenerate"].fillna(False).astype(bool)
    kept = sharpes[usable]
    if len(kept) < 3:
        return None
    # qs-pg3r: estimate WITHIN a cost tier. Running one strategy at five cost assumptions
    # produces a Sharpe spread that is DETERMINISTIC — `overnight_etf_truecost_e2e` goes
    # +1.167 (0bps) -> -0.002 (central) -> -3.486 (10bps), perfectly monotone — and feeding it
    # to a statistic that means "how much do comparable attempts vary" pushed that family's
    # sr_std to 1.9125 and its expected-max benchmark to ~5.7. No real strategy clears 5.7, so
    # the family was being punished for having RECORDED ITS COSTS MORE HONESTLY. That is the
    # charge running backwards: it exists to stop over-claiming, not to make completeness fatal.
    #
    # Never-lenient by construction: the MAX across tiers is taken, not the min or the pooled
    # value, so a family cannot buy a cheaper bar by adding a tier. And `gates.py` still floors
    # the whole thing at the analytic null (`sr_std = max(analytic_null, realized)`), so a
    # within-tier estimate can never drop the bar below where no history at all would put it.
    tiers = rows.get("cost_scenario")
    if tiers is None:
        return float(kept.std())
    labels = tiers.reindex(kept.index).map(lambda v: "" if pd.isna(v) else str(v))
    if labels.nunique(dropna=False) <= 1:
        return float(kept.std())
    per_tier = [float(g.std()) for _, g in kept.groupby(labels, dropna=False) if len(g) >= 3]
    # Fewer than 3 rows in every tier => no honest within-tier estimate exists; fall back to
    # the pooled figure rather than inventing a smaller one (the lenient direction).
    return max(per_tier) if per_tier else float(kept.std())


def _cumulative_trials(rows: pd.DataFrame) -> int:
    """Cumulative multiple-testing charge over rows that form ONE research direction.

    Row classes by ``n_trials_effective_scope``:

    * ``"family-union"`` — ``n_trials_effective`` embedded the FULL alias-union history at
      write time, so the max of these rows alone is the direction's honest running total
      (idempotent under re-runs and shared sweep budgets).
    * anything else (legacy / pre-union / ``"local"`` opt-out) — written while each
      spelling (lineage) accumulated its charge independently, so lineages must be
      SUMMED: within one spelling, max ``n_trials_effective`` if present (that lineage's
      full charge at write time), else the sum of local ``n_trials``. Taking the max
      ACROSS spellings would silently forgive the smaller lineage's charge — the exact
      leniency hole a registered alias (qs-dgj) must not open.

    Result: ``max(union charge, sum of per-lineage charges)`` — never lenient. Residual
    bias is conservative only (an alias registered after union rows exist keeps its
    pre-merge charge visible until a newer union row embeds it).
    """
    if rows.empty:
        return 0
    empty = pd.Series(dtype=float)
    eff = pd.to_numeric(rows.get("n_trials_effective", empty), errors="coerce").reindex(rows.index)
    scope_col = rows.get("n_trials_effective_scope")
    if scope_col is None:
        scope = pd.Series("", index=rows.index)
    else:
        scope = scope_col.map(lambda v: "" if pd.isna(v) else str(v))
    union_eff = eff[scope == "family-union"].dropna()
    union_charge = int(union_eff.max()) if len(union_eff) else 0
    pre = rows[scope != "family-union"]
    lineage_total = 0
    if not pre.empty:
        fam = pre["family"].map(str) if "family" in pre.columns else pd.Series("", index=pre.index)
        for _, sub in pre.groupby(fam):
            sub_eff = pd.to_numeric(sub.get("n_trials_effective", empty), errors="coerce").dropna()
            if len(sub_eff):
                lineage_total += int(sub_eff.max())
            else:
                lineage_total += int(
                    pd.to_numeric(sub.get("n_trials", empty), errors="coerce").fillna(0).sum()
                )
    return max(union_charge, lineage_total)


# Strategy-stack layer. Named ``stack`` rather than ``layer`` -- "layer" is the canonical word in
# this repo for the data stages (L0/L1/L2), and one word with two meanings was the root of the
# 2026-07-07 scoreboard layer-mixing incident (a macro vol-target overlay's PASS shared a board with
# cross-sectional alpha and read as "6 alphas passed"). See ADR-0001.
#   alpha   -- stock-selection/timing signals: claim a predictive edge, ask "DSR vs the null"
#   overlay -- risk/position overlays (vol-target / VRP de-risking / stop-loss) wrapped on an
#             existing book: ask "net gain vs the bare benchmark" (a DSR PASS is often just
#             beta + risk control smoothing the curve)
#   book    -- portfolio-level assembly (risk-parity / ERC / multi-sleeve): ask portfolio quality + tail
STACKS: tuple[str, ...] = ("alpha", "overlay", "book")

# The role an experiment plays within its family (qs-armc). One e2e script usually registers both
# a **strategy arm** and a **control arm** (buy-and-hold, the un-overlaid raw leg, an MA200
# filter); both are worth archiving -- only reproducible numbers can be reconciled. But they are
# never the same kind of thing: a control arm is not a candidate strategy, and listing it as a
# family result is the report lying. Measured cost: before the audit, 8 families' "best row" was
# their own control, 7 of the 31 PASS rows were themselves benchmarks (the raw legs of the
# macro_vol_target cluster, vrp_timing's buy-and-hold), and the strategy arms of the four
# families macro_vol_target / macro_overlay / mvt_ / high52w_timing **could not beat their own
# declared control** yet were all recorded as PASS.
#
# What is deliberately **not** done: control arms still count toward family_history's trial
# charge. Excluding them would loosen the gate, and family_history's contract is "never relax";
# charging a bit more is the conservative direction, hence safe.
ARMS: tuple[str, ...] = ("strategy", "control")

#: The name the projection layer gives "this row never declared an arm at all". **Not** a third
#: member of :data:`ARMS` -- ARMS is the closed vocabulary the write side may declare; this is the
#: read model's rendering of "nothing was declared" itself, and is never written back to parquet.
ARM_UNDECLARED = "undeclared"

#: How the scoreboard renders "this direction has no row that can be adjudicated as a candidate".
#: Likewise it lives only in the projection: the append-only log's verdict is only ever PASS /
#: REJECT (`tests/experiment/test_ledger_integrity.py` pins this), and the iron rule of ADR-0004 is
#: **touch the projection, never the log**.
VERDICT_UNDECLARED = "UNDECLARED"

# family-name prefix -> stack backfill map (legacy rows have no stack column; new experiments may pass stack= explicitly).
_STACK_PREFIXES: tuple[tuple[str, str], ...] = (
    ("macro_overlay", "overlay"),
    ("macro_vol_target", "overlay"),
    ("mvt_", "overlay"),  # mvt = short alias of macro_vol_target (same strategy, historical naming)
    ("vrp_", "overlay"),
    ("risk_parity", "book"),
    ("erc", "book"),
    ("multi_asset", "book"),
    ("ensemble", "book"),
)


def infer_stack(family: str) -> str:
    """Classify a family name into its strategy-stack level (legacy-row backfill).

    Explicit ``stack=`` at record time always wins; this prefix map only covers the
    known historical families. Anything unrecognized is ``alpha`` — the default claim
    an experiment makes (including single-asset timing, which asserts an edge)."""
    for prefix, stack in _STACK_PREFIXES:
        if family.startswith(prefix):
            return stack
    return "alpha"


# The market dimension (market) is a first-class ledger key: a verdict holds only for "the market it
# was run on" -- a momentum REJECTed on US is not automatically revived by moving it to CN, and a CN
# micro-cap PASS is not extrapolated to US. New experiments must pass run_experiment(market=...)
# (which also governs the annualization calendar / trade_mode gate / cost tier); historical rows are
# backfilled by family-name prefix, but **only the unambiguous ones** (fx_/crypto_ spelled in the
# name), the rest stay blank -- a wrongly labelled market is more toxic than a blank (a blank gets
# chased down, a wrong label gets believed). The "rationale" for which market a family is tested on
# first = data availability x propshop capacity shelter: US (committed daily baseline + PIT
# constituents) is the default cross-sectional proving ground; CN (fornax jqdata, with T+1 / price
# limits / no-short imposed by MarketStructure) is home turf for the micro-cap capacity corner;
# crypto (okx 24/7) / FX are used only when the signal naturally belongs to that market.
_MARKET_PREFIXES: tuple[tuple[str, str], ...] = (
    ("fx_", "fx.spot"),
    ("dc_fx", "fx.spot"),
    ("crypto_", "crypto.spot"),
    ("dc_crypto", "crypto.spot"),
)


def infer_market(family: str) -> str:
    """Backfill a legacy row's market from its family name — unambiguous prefixes only.

    Anything not literally named after its market returns "" (unknown): a wrong
    market label poisons the per-market scoreboard, an empty one just asks a question.
    """
    for prefix, market in _MARKET_PREFIXES:
        if family.startswith(prefix):
            return market
    return ""


_GATE_COLS = [
    "gate_data_quality",
    "gate_truncation_invariance",
    "gate_trade_mode",
    "gate_deflated_sharpe",
    "gate_crowding",
]


def _blocked_by(row: pd.Series) -> str:
    """The first gate that failed for a rejected run, or '-' for a pass."""
    if str(row.get("verdict")) == "PASS":
        return "-"
    for g in _GATE_COLS:
        if str(row.get(g)) == "fail":
            return g.replace("gate_", "")
    return "-"


#: A PASS below this is not a deployable book whatever its delta. Two rows in the live ledger
#: cleared their gate at Sharpe 0.102 and 0.189 — only because their benchmark was 0.087.
MIN_DEPLOYABLE_SHARPE = 0.3


def unreviewable_passes(ledger: pd.DataFrame) -> pd.DataFrame:
    """PASS rows nobody can check — the gate that would have caught them never ran (qs-tuyo).

    An audit of the live ledger found 13 of 15 PASS rows with **no recorded sample span** and 9
    with **no declared benchmark**. Those are not strict-or-lenient questions; they are rows where
    the claim cannot be examined at all. And the consequence is nameable: "the raw leg beats its
    own overlays" is exactly why ``macro_vol_target_SPX`` and ``macro_vol_target_momentum`` are
    REJECT, yet the same shape passes in ``macro_vol_target`` and ``mvt_mom`` — **they did not
    clear the gate, they bypassed it, and the bypass was simply not declaring** ``benchmark=``.

    The write path now refuses that (``run_experiment`` raises for an overlay with no benchmark),
    but the historical rows remain and the scoreboard still presents them as wins. Showing them
    silently is the second act of the same mistake, so they are marked instead.

    Five reasons, reported together rather than one at a time — a row can have all five and
    fixing them one per round wastes a round each:

    * ``no benchmark`` — an overlay claims an increment over a naked leg; without the leg the
      claim was never tested (alpha-stack rows are judged vs zero and are exempt);
    * ``no span`` — the gate's severity is entirely a function of sample length, so an unrecorded
      span means the verdict cannot be re-derived (qs-4hvf);
    * ``below floor`` — clearing a delta says nothing about whether the absolute level is worth
      trading;
    * ``beta dominated`` — the row's own tearsheet says its Sharpe is mostly market beta
      (qs-e1nu.35). This is the same objection as ``below floor`` seen from the other side:
      below-floor guards "cleared a delta ≠ the absolute level is tradable", and this one guards
      "the absolute level is high ≠ this strategy earned it". Note the asymmetry with
      ``gate_report_beta_dominated``, which is WARN by design and right to be — a deliberate
      beta-tilt pod is legitimate, so it must not FAIL; but legitimate is not the same as
      unqualified, and the board is where the qualification belongs;
    * ``financing undisclosed`` — the row's own tearsheet says its risk-adjusted ratios were
      computed as if the book were self-financing when it demonstrably was not, or that nobody
      said what it was (qs-e1nu.38). Same shape as ``beta dominated``, same asymmetry with its
      warn-only gate, and the same answer: a genuinely self-financing book is legitimate, an
      unpriced one is a Sharpe computed on a leg somebody else is paying for. Measured: after
      qs-e1nu.34/.35 the single remaining unqualified PASS was a multi-asset TREND book —
      levered futures by construction — carrying ``financing_source=None``.

    Only PASS rows are audited: a REJECT missing its span is a bookkeeping gap, not something
    anyone staked money on.
    """
    if ledger.empty or "verdict" not in ledger.columns:
        return ledger.iloc[:0] if isinstance(ledger, pd.DataFrame) else pd.DataFrame()
    rows = ledger[ledger["verdict"].astype(str) == "PASS"].copy()
    if rows.empty:
        return rows.assign(reason=pd.Series(dtype=str))

    stack = rows["stack"] if "stack" in rows.columns else pd.Series("", index=rows.index)
    bench = (
        rows["benchmark_sharpe"]
        if "benchmark_sharpe" in rows.columns
        else pd.Series(pd.NA, index=rows.index)
    )
    span = rows["ts_n_obs"] if "ts_n_obs" in rows.columns else pd.Series(pd.NA, index=rows.index)
    sharpe = pd.to_numeric(rows.get("sharpe", pd.Series(dtype=float)), errors="coerce")
    # The row's OWN verdict on itself. Reading the recorded flag rather than re-deriving it from
    # ts_beta / ts_alpha_sharpe keeps one definition of "beta dominated" (Tearsheet.beta_dominated
    # measures the FITTED-beta residual, which a leverage-blind ratio here would get wrong), and a
    # legacy row that predates the tearsheet stays silent instead of being judged by a rule that
    # did not exist when it ran.
    dominated = (
        rows["ts_beta_dominated"]
        if "ts_beta_dominated" in rows.columns
        else pd.Series(pd.NA, index=rows.index)
    )
    alpha = pd.to_numeric(rows.get("ts_alpha_sharpe", pd.Series(dtype=float)), errors="coerce")
    # Same read-what-the-row-recorded rule as `dominated` above: Tearsheet.financing_undisclosed
    # knows whether the book demonstrably WAS levered, which a bare `financing_source is None`
    # here cannot tell from a book that legitimately needs no financing.
    unfinanced = (
        rows["ts_financing_undisclosed"]
        if "ts_financing_undisclosed" in rows.columns
        else pd.Series(pd.NA, index=rows.index)
    )
    source = (
        rows["financing_source"]
        if "financing_source" in rows.columns
        else pd.Series(pd.NA, index=rows.index)
    )

    reasons: list[str] = []
    for i in rows.index:
        why: list[str] = []
        if str(stack.get(i, "")) == "overlay" and pd.isna(bench.get(i)):
            why.append("no benchmark (overlay gate never ran)")
        if pd.isna(span.get(i)):
            why.append("no span (verdict cannot be re-derived)")
        s = sharpe.get(i)
        if pd.notna(s) and float(s) < MIN_DEPLOYABLE_SHARPE:
            why.append(f"below floor (Sharpe {float(s):.3f} < {MIN_DEPLOYABLE_SHARPE})")
        d = dominated.get(i)
        if pd.notna(d) and bool(d):
            a = alpha.get(i)
            residual = (
                f"residual alpha {float(a):+.3f}" if pd.notna(a) else "residual alpha unrecorded"
            )
            why.append(f"beta dominated ({residual}, not this book's own)")
        f = unfinanced.get(i)
        if pd.notna(f) and bool(f):
            src = source.get(i)
            named = f"source {src!s}" if pd.notna(src) and str(src) else "no source declared"
            why.append(f"financing undisclosed ({named}; ratios assume self-financing)")
        reasons.append("; ".join(why))
    rows["reason"] = reasons
    return rows[rows["reason"] != ""]


def _candidate_mask(sub: pd.DataFrame) -> pd.Series:
    """Which rows of one family may stand as its result — the CANDIDATE pool (qs-e1nu.23).

    An empty ``arm`` is **undeclared**: not a control, and not a candidate either. Reading an
    unknown as a candidate is the lenient direction, and leniency is the one thing a scoreboard
    that exists to make multiple testing visible must never be. But refusing every undeclared
    row would empty 122 of 143 families — a board nobody can read is not a stricter board — so
    the demotion rests on two NARROW, independent grounds, each of which says the row's claim is
    specifically unsupportable rather than merely old:

    1. **the family already declares arms.** A row that stayed silent while its siblings
       declared is stale, not legacy. Measured case: ``top_overlay_rig``'s four naive baselines
       were re-run as ``arm="control"``, while ``_derisk_0.5`` / ``_derisk_1`` kept the old
       ``n_trials_effective`` (5/10 vs 30-45) and the old ``benchmark_sharpe`` — they are the
       look-ahead oracle rows that ``research/top_overlay_e2e.py`` documents as "an upper bound
       proving the rig, never a result", and they topped the whole overlay stack at 1.010/0.886.
    2. **the stack is ``overlay``.** An overlay verdict is comparative by construction (ΔSharpe
       over a naked leg); a row that does not say which side of the comparison it is on cannot
       support the claim at all. Measured case: ``top_cn_issuance``, six rows with zero
       declarations, whose only two PASSes are ``_base_voltarget`` and ``_guard_nearhigh`` —
       exp_id suffixes its sister families declare as ``arm="control"``.

    An ``alpha`` row is judged against ZERO, so which arm it is does not change what its number
    means; that is why ground 2 stops at overlay instead of demoting the whole pre-arm era.
    """
    arm = sub["arm"]
    if arm.notna().any():  # ground 1: this family knows how to declare, so silence is stale
        return arm == "strategy"
    return sub["_stack"] != "overlay"  # ground 2: an undeclared comparative claim is no claim


def _headline_index(pool: pd.DataFrame) -> Any:
    """Which row of ``pool`` carries the family's line — best Sharpe, with an all-NA guard.

    ``Series.idxmax()`` on an all-NA column returns NaN (pandas already warns that it will
    raise), and the caller's ``df.loc[[nan]]`` then dies with a ``KeyError``. Narrowing the
    pool to candidates made that reachable for the first time: a family whose *candidate* rows
    have no Sharpe while a non-candidate does used to be rescued by the wider pool. Through the
    harness it stays unreachable — every recorded run has a finite Sharpe, pinned by
    ``tests/experiment/test_ledger_integrity.py::test_ledger_sharpe_is_finite`` — but
    ``union_by_name`` reads a parquet written before the column existed as NULL, so a
    hand-written or legacy file can produce it.
    A family with nothing comparable still deserves its line, so fall back to the pool's first
    row: a deterministic metadata carrier, and still never a non-candidate.
    """
    scores = pd.to_numeric(pool["sharpe"], errors="coerce")
    return scores.idxmax() if bool(scores.notna().any()) else pool.index[0]


#: Columns that describe an OUTCOME rather than a label. Two rows agreeing on every one of them
#: ran the same book, whatever ``family=`` each was typed under: the realized scoring window, the
#: parameterisation, the turnover, and the whole tearsheet. Deliberately excludes ``family`` /
#: ``exp_id`` / ``arm`` / ``n_trials`` — those are exactly what a second recording of one book is
#: free to differ on, and keying on them is how the duplicate stayed invisible.
_RESULT_FIELDS: tuple[str, ...] = (
    "oos_start",
    "oos_end",
    "oos_n_bars",
    "periods_per_year",
    "lookback",
    "holding",
    "market",
    "stack",
    "turnover_ann",
    "ts_n_obs",
    "ts_beta",
    "ts_alpha_sharpe",
    "ts_cagr",
    "ts_max_drawdown",
)


def _book_fingerprint(df: pd.DataFrame) -> pd.Series:
    """A per-row identity for "the same book", or ``""`` when the row cannot be identified.

    Keyed on the BIT PATTERN of ``sharpe`` (``repr`` of the float, all 17 significant digits)
    plus every result field the frame carries. A backtest reproducing another's Sharpe to the
    last bit — and agreeing on the scoring window, the parameters and the whole tearsheet — is
    not a coincidence at 53 bits of mantissa; it is the same run recorded twice. Rounding here
    would trade that certainty for a similarity threshold nobody can defend, so it stays exact.

    A row with no finite Sharpe gets ``""`` and matches nothing, including other blank rows:
    an unidentifiable row must not be pulled into a group and take a verdict from it.
    """
    sharpe = pd.to_numeric(df.get("sharpe", pd.Series(dtype=float)), errors="coerce")
    parts = [sharpe.map(lambda v: repr(float(v)) if pd.notna(v) else "")]
    for col in _RESULT_FIELDS:
        if col in df.columns:
            parts.append(df[col].map(lambda v: "" if pd.isna(v) else repr(v)))
    joined = parts[0].copy()
    for extra in parts[1:]:
        joined = joined.str.cat(extra, sep="|")
    return joined.where(sharpe.notna(), "")


def _charge(df: pd.DataFrame) -> pd.Series:
    """What each row was charged for multiple testing — never-lenient, so the larger figure wins.

    ``n_trials_effective`` is the family-history-aware charge and ``n_trials`` the run's own
    budget; a row carrying both is charged the higher, and a row carrying neither is charged 0
    rather than excused, so it can never outrank a row that declared something.
    """
    eff = pd.to_numeric(df.get("n_trials_effective", pd.Series(dtype=float)), errors="coerce")
    own = pd.to_numeric(df.get("n_trials", pd.Series(dtype=float)), errors="coerce")
    return pd.concat([eff, own], axis=1).max(axis=1, skipna=True).fillna(0.0)


def _verdict_at_highest_charge(df: pd.DataFrame, fp: pd.Series) -> dict[str, tuple[str, str]]:
    """For each book on the ledger, the ``(verdict, blocked_by)`` recorded at its highest charge.

    The Deflated Sharpe's billing boundary is ``family``, and ``family=`` is free text at the
    call site: renaming an arm zeroes ``family_history`` and the same book is re-charged from
    scratch, so one book can sit on the log as a cheap PASS and an expensive REJECT at once
    (qs-e1nu.34 — it happened twice, both times landing on the PASS board). ``_cumulative_trials``
    already states the rule this restores: a charge is never forgiven. The honest verdict for a
    book is therefore the one it got when it was charged in full.

    Ties go to the harsher verdict for the same reason — where the log disagrees with itself at
    equal charge, presenting the lenient side is a choice, and it is the one choice this module
    exists to refuse.

    ``fp`` is passed in rather than recomputed so that the map and its lookups are keyed by the
    SAME frame. Fingerprinting the ledger here and the headline rows later reads as equivalent
    and is not: by then the projection has back-filled ``market``, which silently adds a field to
    one side of the key and nothing ever matches — a duplicate-detector that always answers "no
    duplicates" looks exactly like a clean ledger.
    """
    if "verdict" not in df.columns:
        return {}
    charge = _charge(df)
    blocked = df["blocked_by"] if "blocked_by" in df.columns else pd.Series("-", index=df.index)
    honest: dict[str, tuple[str, str]] = {}
    best_charge: dict[str, float] = {}
    for i in df.index:
        key = str(fp.get(i, ""))
        if not key:
            continue
        c = float(charge.get(i, 0.0))
        verdict = str(df["verdict"].get(i, ""))
        seen = best_charge.get(key)
        harsher_tie = (
            seen is not None and c == seen and honest[key][0] == "PASS" and verdict != "PASS"
        )
        if seen is None or c > seen or harsher_tie:
            best_charge[key] = max(c, seen if seen is not None else c)
            honest[key] = (verdict, str(blocked.get(i, "-")))
    return honest


def _projection_keys(ledger: pd.DataFrame) -> pd.DataFrame:
    """A copy with the private columns every projection of this ledger reads.

    ``_canonical`` collapses alias spellings to one direction; ``_stack`` back-fills the layer
    for legacy rows; ``arm`` is materialized as all-NA when the column predates ``qs-armc``, so
    the candidate rule can read it unconditionally. Underscore-prefixed because they are the
    read model's, never the log's — none of them is ever written back.
    """
    df = ledger.copy()
    df["_canonical"] = df["family"].map(lambda f: canonical_family(str(f)))
    # arm (qs-armc): a control arm is only a reference column, never listed as a family result. **Empty
    # = undeclared**, neither control nor candidate (qs-e1nu.23) -- see _candidate_mask; deliberately
    # no fillna("strategy") here.
    if "arm" not in df.columns:
        df["arm"] = pd.NA
    stack_raw = df["stack"] if "stack" in df.columns else pd.Series(pd.NA, index=df.index)
    df["_stack"] = stack_raw.fillna(df["_canonical"].map(lambda f: infer_stack(str(f))))
    return df


def candidate_rows(ledger: pd.DataFrame) -> pd.DataFrame:
    """The rows that may stand as their family's RESULT, per :func:`_candidate_mask`.

    **One rule, every projection** (qs-e1nu.23). The scoreboard is not the only surface that
    picks a family's best row: :func:`quant.alpha.catalog.join_ledger_status` does the same for
    the factor-catalog page and the ``/api/reports/factor-catalog`` endpoint. Measured on the
    live canonical ledger while this rule lived only inside ``scoreboard``, the two surfaces
    disagreed on four families and eight-vs-four PASSes — the catalog still headlined
    ``top_overlay_rig`` at **1.010**, the exact look-ahead oracle the scoreboard had just
    stopped presenting. A second, more lenient copy of a judgment is how the first one gets
    quietly undone, so the rule lives here and both surfaces call it.

    Returns a subset of ``ledger`` — original columns, original index — so callers keep their
    own matching (raw spelling vs canonical) and their own presentation. A family with no
    candidate contributes NO rows; presenting that absence is the caller's job, and it is never
    a verdict (the scoreboard reads it as :data:`VERDICT_UNDECLARED`).
    """
    if ledger.empty or "family" not in ledger.columns:
        return ledger
    df = _projection_keys(ledger)
    masks = [_candidate_mask(sub) for _, sub in df.groupby("_canonical")]
    keep = pd.concat(masks).reindex(ledger.index, fill_value=False).astype(bool)
    return ledger.loc[keep]


def scoreboard(ledger: pd.DataFrame) -> pd.DataFrame:
    """Honest research scoreboard: the best (max-Sharpe) run per family, sorted descending,
    annotated with the verdict, the gate that blocked it, and how many runs that family took.

    Reading it top-to-bottom is the multiple-testing reality made visible — how many distinct
    families were tried and how few cleared the gates (the N behind the Deflated Sharpe).

    Family aliases (``config/family_aliases.json``) collapse to the canonical name so
    ``mvt_mom`` and ``macro_vol_target_momentum`` do not double-count as two directions.
    Non-canonical spellings that appeared are retained in the ``aliases`` column.

    The headline of a family is its best CANDIDATE row (:func:`_candidate_mask`), and the ``arm``
    column says which kind of row answered. A family with no candidate at all keeps its line —
    ``n_runs`` / ``cum_trials`` / ``aliases`` are unchanged, because dropping it would hide work
    and shrink the honest N — but every column that would state a RESULT (``sharpe``,
    ``verdict``, ``blocked_by``, ``dsr_prob``, ``beats_control``, ``deployable``) reads as
    :data:`VERDICT_UNDECLARED` / empty. Three of the seven PASS rows in the live canonical
    ledger were exactly this: a control or a stale look-ahead row presented as the direction's
    result.

    **Touch the projection, not the log (ADR-0004).** Nothing here is written back: the append-only log keeps its
    rows verbatim, ``VERDICT_UNDECLARED`` never reaches a parquet, and
    :func:`family_history` / :func:`_cumulative_trials` are untouched — a demoted row is still
    charged in full, because the search really happened and forgiving its charge would be the
    lenient direction. Physically retiring the two oracle rows in the canonical ledger is an
    owner decision on the log; the projection's only job is to stop presenting them.
    """
    if ledger.empty:
        return ledger
    # _canonical / arm / _stack (the candidate criterion needs stack, while the stack backfill originally
    # happened only on best; here a private copy is computed at row level first, on the same basis as
    # best["stack"] below, leaving the output stack column unchanged).
    df = _projection_keys(ledger)
    df["blocked_by"] = df.apply(_blocked_by, axis=1)

    headline_idx: list[Any] = []
    no_candidate: set[str] = set()
    for canon, sub in df.groupby("_canonical"):
        pool = sub[_candidate_mask(sub)]
        if pool.empty:
            # This direction has no adjudicable candidate row at all. **Keep it on the board**: silently
            # dropping the row would hide work already done, and n_runs / cum_trials are part of the
            # honest N and must never shrink because of the downgrade. The max-Sharpe row is taken
            # only to carry the family metadata (aliases / market / stack); its claim columns are all
            # masked below -- nobody should read "what this direction turned up" off this row.
            no_candidate.add(str(canon))
            pool = sub
        headline_idx.append(_headline_index(pool))
    best = df.loc[headline_idx].copy()
    best["family"] = best["_canonical"]
    best["n_runs"] = df.groupby("_canonical").size().reindex(best["_canonical"]).to_numpy()
    # Visible alias debt: other spellings present in the ledger for this direction.
    alias_labels: dict[str, str] = {}
    for canon, spellings in df.groupby("_canonical")["family"]:
        others = sorted({str(x) for x in spellings if str(x) != str(canon)})
        alias_labels[str(canon)] = ",".join(others) if others else "-"
    best["aliases"] = best["_canonical"].map(alias_labels).to_numpy()
    # A PASS nobody can check must not read as a clean win (qs-tuyo): the board is the human-
    # facing surface, and presenting a bypassed gate beside a cleared one is the second act of
    # the same silent failure.
    flagged = set(unreviewable_passes(df).get("exp_id", pd.Series(dtype=str)).astype(str))
    best["unreviewable"] = best["exp_id"].astype(str).isin(flagged)
    # cumulative multiple-testing charge per direction — the honest N behind the family's
    # Deflated Sharpe across rounds. Same semantics as family_history (_cumulative_trials):
    # union-scoped rows win by max; pre-union alias lineages are summed, never max'd.
    cum = {str(canon): _cumulative_trials(sub) for canon, sub in df.groupby("_canonical")}
    best["cum_trials"] = best["_canonical"].map(cum).astype(int).to_numpy()
    if "dsr_prob" not in df.columns:
        best["dsr_prob"] = float("nan")
    # Strategy-stack layer: new rows carry a stack column, legacy rows are backfilled by family name --
    # the three layers are never ranked on one board again; an overlay's beta + risk-control Sharpe
    # must not sit above alpha posing as the strongest result.
    if "stack" not in best.columns:
        best["stack"] = pd.NA
    best["stack"] = best["stack"].fillna(best["family"].map(infer_stack))
    # Market dimension: an explicitly recorded market always wins; legacy blank rows are backfilled by
    # unambiguous prefix, the rest stay blank. Sorting is by (stack, market, sharpe) -- within one
    # layer blocked by market, so the table reads as "one section per market"; retesting a family
    # on another market is a new row, and verdicts are not extrapolated across markets.
    if "market" not in best.columns:
        best["market"] = ""
    best["market"] = best["market"].fillna("")
    inferred = best["family"].map(infer_market)
    best.loc[best["market"] == "", "market"] = inferred[best["market"] == ""]
    # deployable = confirmed AND incubation.passed (CONTEXT.md / qs-av1). Absent
    # on legacy rows → NA so the desk column always exists without inventing True.
    if "deployable" not in best.columns:
        best["deployable"] = pd.NA
    # Control-arm result (qs-armc): how the benchmark the family itself declared performed. A row with
    # beats_control False means **the family's idea failed**, regardless of what verdict it recorded
    # -- a timing rule that cannot beat buy-and-hold, or an overlay that cannot beat the bare leg,
    # can still get a DSR-vs-zero PASS. <NA> = no control declared, i.e. "nobody has verified it is
    # better than doing nothing", which is not the same thing as True.
    ctrl_best = (
        df[df["arm"] == "control"].groupby("_canonical")["sharpe"].max()
        if (df["arm"] == "control").any()
        else pd.Series(dtype=float)
    )
    best["control_sharpe"] = best["_canonical"].map(ctrl_best).to_numpy()
    best["beats_control"] = pd.array(
        [
            pd.NA if pd.isna(c) else bool(s > c)
            for s, c in zip(best["sharpe"], best["control_sharpe"], strict=True)
        ],
        dtype="boolean",
    )
    # Whose result the top row on the board really is -- readers should not have to dig through the log to know (qs-e1nu.23).
    best["arm"] = best["arm"].fillna(ARM_UNDECLARED)
    # A book booked under different family names and therefore charged repeatedly (qs-e1nu.34): present the
    # verdict from the time it was **charged the most**. Renaming would let family_history reset to zero
    # and charge again, so the cheap branch is not a more lenient verdict, it is an unpaid bill of the
    # same search. The verdict moves together with blocked_by -- moving only the verdict would leave
    # "REJECT but no gate failed" rows, reading as if the projection had invented a veto itself.
    fingerprints = _book_fingerprint(df)
    honest = _verdict_at_highest_charge(df, fingerprints)
    twin_verdict, twin_blocked = [], []
    for i in best.index:
        recorded = (str(best["verdict"].get(i, "")), str(best["blocked_by"].get(i, "-")))
        twin = honest.get(str(fingerprints.get(i, "")), recorded)
        twin_verdict.append(twin[0])
        twin_blocked.append(twin[1])
    best["verdict"] = twin_verdict
    best["blocked_by"] = twin_blocked
    # The alpha shown on the board -- the reason harness.py wrote when it landed the flat ts_* columns was
    # "so the scoreboard can rank on ALPHA instead of an absolute Sharpe that may be mostly market beta",
    # yet the scoreboard had no column carrying it until now (qs-e1nu.35). Empty = this row left no
    # tearsheet, not 0.
    best["alpha_sharpe"] = pd.to_numeric(
        best.get("ts_alpha_sharpe", pd.Series(pd.NA, index=best.index)), errors="coerce"
    )
    # Families with an empty candidate pool: the row stays (work happened), but the claim columns are not
    # presented at all. Deliberately do not touch n_runs / cum_trials / n_trials / aliases here -- those
    # are the bookkeeping of "how many times the search happened", and the downgrade must not undercharge
    # by one bit (never lenient, see _cumulative_trials).
    # Use Series.where rather than .loc assignment: the dtype of a masked column is decided by the data
    # (deployable may be numpy bool), and writing pd.NA into it is a FutureWarning in pandas 2 and will
    # raise in future; where upcasts properly.
    keep = ~best["_canonical"].astype(str).isin(no_candidate).to_numpy()
    best["verdict"] = best["verdict"].where(keep, VERDICT_UNDECLARED)
    best["sharpe"] = best["sharpe"].where(keep)  # no candidate = no result to report
    best["blocked_by"] = best["blocked_by"].where(keep, "-")
    best["dsr_prob"] = best["dsr_prob"].where(keep)
    best["deployable"] = best["deployable"].where(keep, pd.NA)
    # NaN > 0.61 evaluates to False, reading as "the candidate lost"; the truth is there is no candidate to compare.
    best["beats_control"] = best["beats_control"].where(keep, pd.NA)
    # unreviewable is a **claim derived from the masked row** ("this PASS cannot be re-reviewed" / "it can").
    # Leaving a comment on the claim after the claim columns are all empty would make readers think the row
    # still has a verdict to talk about -- and False is worse: it says "this row is fine", whereas the truth
    # is the row should not be treated as this direction's result at all. Cast to nullable boolean, the
    # same kind of "nothing to say" as deployable / beats_control.
    best["unreviewable"] = best["unreviewable"].astype("boolean").where(keep, pd.NA)
    best["alpha_sharpe"] = best["alpha_sharpe"].where(keep)
    cols = [
        "stack",
        "market",
        "family",
        "aliases",
        "arm",
        "sharpe",
        # Next to the absolute Sharpe always comes its residual -- a top row whose alpha is -3.883 should not
        # need the reader to dig into the tearsheet to find out (qs-e1nu.35).
        "alpha_sharpe",
        "verdict",
        "blocked_by",
        "n_trials",
        "cum_trials",
        "dsr_prob",
        "control_sharpe",
        "beats_control",
        # a PASS whose gate never ran must not read as a clean win (qs-tuyo)
        "unreviewable",
        "n_runs",
        "deployable",
    ]
    best["_stack_order"] = best["stack"].map(list(STACKS).index)
    # Once a row records for itself "my Sharpe is mostly beta", it ranks after rows that did not record that
    # (qs-e1nu.35). The primary sort key is unchanged: 11/14 PASS rows left no tearsheet at all, and using a
    # mostly-empty column as the primary key would rank "residual never tested" and "residual negative" as
    # the same thing. Deliberately beta-tilted pods are legitimate (the gate only warns, which is correct),
    # but legitimate does not mean sitting ahead of real alpha on a height one did not earn. **Unrecorded =
    # no downgrade**: treat unknown as unknown; using today's rules to retroactively judge yesterday's rows
    # is another kind of dishonesty.
    dominated_col = best.get("ts_beta_dominated", pd.Series(pd.NA, index=best.index))
    best["_beta_dominated"] = [bool(v) if pd.notna(v) else False for v in dominated_col]
    out = best.sort_values(
        ["_stack_order", "market", "_beta_dominated", "sharpe"],
        ascending=[True, True, True, False],
    )
    return out[cols].reset_index(drop=True)
