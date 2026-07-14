"""Declarative data contracts — the catalog layer over :mod:`quant.data.quality`.

``quality.audit_bars`` and ``health.health_report`` are the *check primitives*:
hand them a frame and they judge it against thresholds passed at the call site.
This module adds the missing declarative layer a standard fin-data pipeline has —
a **data contract** per dataset that states, in one machine- and human-readable
place, what the dataset *is* and what a consumer may assume:

* schema (columns → coarse dtype kind) and grain (primary key),
* coverage (declared start / end or ``rolling``),
* cadence + freshness SLA (how stale is too stale),
* adjustment / units / timezone conventions,
* point-in-time correctness (``pit``: no lookahead),
* provenance (source + on-disk path) and the legality thresholds that decide
  PASS / WARN / FAIL.

A contract is a YAML file under ``config/data_contracts/<id>.yaml``.
:func:`load_catalog` reads them all; :func:`validate_contract` checks a real
sample *against its own declaration* (reusing the ``Check`` / ``Severity``
vocabulary so a contract verdict reads exactly like a quality report). The
catalog is the one artifact an agent reads to know every dataset's
preassumptions and — after a scan — its health status.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

from quant.data.quality import Check, Severity

# repo-root/config/data_contracts
CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "config" / "data_contracts"

# coarse dtype kinds a contract's schema declares — pandas dtype -> kind
_KIND = {
    "f": "float",
    "i": "int",
    "u": "int",
    "O": "object",
    "M": "datetime",
    "b": "bool",
}

_REQUIRED_FIELDS = ("id", "source", "stage", "path", "grain", "schema")
_VALID_STAGES = {"raw", "bars", "panel"}


def _dtype_kind(dtype: Any) -> str:
    """Map a pandas dtype to the coarse kind a contract schema uses."""
    return _KIND.get(getattr(dtype, "kind", "O"), "object")


@dataclass
class Contract:
    """One dataset's declared contract. The fields a consumer may rely on."""

    id: str
    source: str  # jqdata / eodhd / crossasset / akshare
    stage: str  # raw / bars / panel
    path: str  # on-disk glob or path template (relative to the source root)
    grain: str  # primary key, e.g. "code x date"
    schema: dict[str, str]  # column -> coarse dtype kind (float/int/object/datetime/bool)
    coverage: dict[str, str] = field(default_factory=dict)  # {start, end} — end may be "rolling"
    cadence: str = "daily"  # daily / minute / event / static
    freshness_sla_days: int | None = None  # max allowed lag of the last obs vs asof; None = frozen
    adjustment: str = "none"  # e.g. "pre_close total-return" / "split+div" / "none"
    timezone: str = "naive"  # UTC / Asia/Shanghai / naive
    pit: bool = False  # point-in-time correct (no lookahead)
    legality: dict[str, Any] = field(default_factory=dict)  # thresholds: min_rows, min_years, ...
    provenance: str = ""  # where it came from / how it was built
    owner: str = ""
    notes: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Contract:
        missing = [f for f in _REQUIRED_FIELDS if f not in d]
        if missing:
            raise ContractError(f"contract missing required field(s): {', '.join(missing)}")
        if d["stage"] not in _VALID_STAGES:
            raise ContractError(
                f"contract {d['id']!r}: stage {d['stage']!r} not one of {sorted(_VALID_STAGES)}"
            )
        known = {
            "id",
            "source",
            "stage",
            "path",
            "grain",
            "schema",
            "coverage",
            "cadence",
            "freshness_sla_days",
            "adjustment",
            "timezone",
            "pit",
            "legality",
            "provenance",
            "owner",
            "notes",
        }
        return cls(**{k: v for k, v in d.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "stage": self.stage,
            "path": self.path,
            "grain": self.grain,
            "schema": self.schema,
            "coverage": self.coverage,
            "cadence": self.cadence,
            "freshness_sla_days": self.freshness_sla_days,
            "adjustment": self.adjustment,
            "timezone": self.timezone,
            "pit": self.pit,
            "legality": self.legality,
            "provenance": self.provenance,
            "owner": self.owner,
            "notes": self.notes,
        }


class ContractError(ValueError):
    """Raised on a malformed contract or a duplicate id in the catalog."""


def load_contract(path: str | Path) -> Contract:
    """Load and validate one contract YAML."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ContractError(f"{path}: contract must be a YAML mapping")
    return Contract.from_dict(data)


def load_catalog(directory: str | Path | None = None) -> dict[str, Contract]:
    """Read every ``*.yaml`` contract under ``directory`` into an id -> Contract map.

    Files whose basename starts with ``_`` (``_schema.yaml`` etc.) are skipped so
    a template can live alongside real contracts. A duplicate ``id`` is an error —
    two files claiming the same dataset would make the catalog ambiguous.
    """
    root = Path(directory) if directory is not None else CONTRACTS_DIR
    if not root.exists():
        return {}
    catalog: dict[str, Contract] = {}
    for f in sorted(root.glob("*.yaml")):
        if f.name.startswith("_"):
            continue
        c = load_contract(f)
        if c.id in catalog:
            raise ContractError(f"duplicate contract id {c.id!r} ({f.name})")
        catalog[c.id] = c
    return catalog


@dataclass
class ContractVerdict:
    """Result of checking a real sample against its declared contract."""

    id: str
    verdict: Severity
    n_rows: int
    actual_start: str | None
    actual_end: str | None
    checks: list[Check]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "verdict": self.verdict.value,
            "n_rows": self.n_rows,
            "actual_start": self.actual_start,
            "actual_end": self.actual_end,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
                for c in self.checks
            ],
        }


def _worst(checks: list[Check]) -> Severity:
    if any(c.severity is Severity.FAIL for c in checks):
        return Severity.FAIL
    if any(c.severity is Severity.WARN for c in checks):
        return Severity.WARN
    return Severity.OK


def _tz_token(declared: str) -> str:
    """First token of a contract's ``timezone`` declaration.

    Declarations are human-annotated — ``"naive (exchange date)"`` → ``naive``,
    ``"UTC (via timestamp)"`` → ``UTC``, ``"Asia/Shanghai"`` → itself.
    """
    head = declared.split("(")[0].strip()
    return head.split()[0] if head else "naive"


def _via_column(declared: str) -> str | None:
    """Epoch-carrier column named by the declaration's ``(via <col>)`` annotation.

    ``"UTC (via timestamp)"`` → ``"timestamp"`` — the declaration itself names which
    column carries the timezone, so the check follows the YAML instead of hard-coding
    a column name (one declaration, both ends enforced)."""
    m = re.search(r"via\s+([A-Za-z_][A-Za-z0-9_]*)", declared)
    return m.group(1) if m else None


def _axis_tz(dates: pd.Series) -> Any:
    """The date axis's tz: ``None`` (naive), a tz object, or ``"mixed"``.

    pandas 2.x parses mixed-offset strings to an *object* column of aware Timestamps
    (no ``.dt`` accessor), so this never touches ``.dt`` on a non-datetimelike series —
    a drifted sample must yield a FAIL check, not crash the catalog scan."""
    if isinstance(dates.dtype, pd.DatetimeTZDtype):
        return dates.dtype.tz
    if dates.dtype.kind == "M":
        return None
    tzs = {getattr(v, "tzinfo", None) for v in dates}
    if tzs == {None}:
        return None
    return next(iter(tzs)) if len(tzs) == 1 else "mixed"


def _tz_matches(axis_tz: Any, decl: str, dates: pd.Series) -> bool:
    """Does the axis tz mean the same zone as the declared one?

    String equality first (``UTC`` vs ``utc``); otherwise compare UTC offsets at the
    sample's edges, so a fixed-offset axis (``UTC+08:00`` parsed from ``+08:00``
    strings) matches its semantically identical named zone (``Asia/Shanghai``)."""
    if str(axis_tz).lower() == decl.lower():
        return True
    try:
        decl_zone = ZoneInfo(decl)
    except (KeyError, ValueError):
        return False
    for probe in (dates.iloc[0], dates.iloc[-1]):
        ts = pd.Timestamp(probe)
        if ts.utcoffset() != ts.tz_convert(decl_zone).utcoffset():
            return False
    return True


def _timezone_check(contract: Contract, df: pd.DataFrame, dates: pd.Series) -> Check:
    """Judge the sample's date-axis tz against the contract's ``timezone`` declaration.

    Severity policy (one declaration, enforced at both ends — read end here):
    a tz-aware axis that contradicts the declaration (wrong zone, mixed offsets, or
    aware-where-naive-declared) is a hard FAIL (downstream naive/aware comparisons
    raise); a naive axis under a named-tz declaration is the on-disk convention for
    date-grain data (calendar dates in that tz) so it passes at daily/event/static
    cadence, but WARNs at minute cadence where naive timestamps are genuinely
    ambiguous — unless the declaration's own ``(via <col>)`` annotation names an
    integer epoch column that carries the zone (the ``us.intraday`` shape).
    """
    axis_tz = _axis_tz(dates)
    decl = _tz_token(str(contract.timezone))
    detail = {"declared": str(contract.timezone), "actual": str(axis_tz) if axis_tz else "naive"}

    def chk(severity: Severity, message: str) -> Check:
        return Check("timezone", severity, message, detail)

    if axis_tz == "mixed":
        return chk(Severity.FAIL, "date axis mixes multiple tz offsets — no single timezone")
    if decl.lower() == "naive":
        if axis_tz is not None:
            return chk(
                Severity.FAIL, f"date axis is tz-aware ({axis_tz}) but contract declares naive"
            )
        return chk(Severity.OK, "naive axis matches declared naive")
    if axis_tz is not None:
        if _tz_matches(axis_tz, decl, dates):
            return chk(Severity.OK, f"date axis tz matches declared {decl}")
        return chk(Severity.FAIL, f"date axis tz {axis_tz} ≠ declared {decl}")
    if contract.cadence == "minute":
        carrier = _via_column(str(contract.timezone))
        if carrier and carrier in df.columns and df[carrier].dtype.kind in "iu":
            return chk(Severity.OK, f"naive datetime column; {decl} carried by `{carrier}`")
        return chk(
            Severity.WARN, f"minute-grain naive timestamps are ambiguous — contract declares {decl}"
        )
    return chk(
        Severity.OK,
        f"naive axis read as {decl} calendar dates (unambiguous at {contract.cadence} grain)",
    )


def _date_series(df: pd.DataFrame, grain: str) -> pd.Series | None:
    """Find the contract's date column in a frame (schema-declared datetime, or common names)."""
    if isinstance(df.index, pd.DatetimeIndex):
        return pd.Series(df.index).dropna()
    for c in df.columns:
        if df[c].dtype.kind == "M":
            return pd.to_datetime(df[c], errors="coerce").dropna()
    for name in ("date", "day", "time", "datetime", "持股日期", "日期", "pubDate", "statDate"):
        if name in df.columns:
            s = pd.to_datetime(df[name], errors="coerce").dropna()
            if len(s):
                return s
    return None


def validate_contract(
    contract: Contract,
    df: pd.DataFrame,
    *,
    asof: pd.Timestamp | str | None = None,
    check_coverage_start: bool = True,
) -> ContractVerdict:
    """Check a real sample ``df`` against ``contract``'s own declaration.

    Reuses the :class:`~quant.data.quality.Check` / :class:`Severity` vocabulary.
    ``asof`` (a date) enables the freshness check for ``rolling`` datasets — the
    last observation may not lag ``asof`` by more than ``freshness_sla_days``.
    Set ``check_coverage_start=False`` when the sample is one partition / one
    symbol of a multi-file dataset — its start says nothing about the whole
    dataset's coverage. Pure and network-free: the caller loads the sample.
    """
    checks: list[Check] = []

    # 1. schema — declared columns present, dtype kind matches
    missing = [c for c in contract.schema if c not in df.columns]
    if missing:
        checks.append(
            Check(
                "schema",
                Severity.FAIL,
                f"missing declared column(s): {', '.join(missing[:8])}"
                + (f" (+{len(missing) - 8} more)" if len(missing) > 8 else ""),
                {"missing": missing},
            )
        )
    else:
        drift = {
            col: (_dtype_kind(df[col].dtype), kind)
            for col, kind in contract.schema.items()
            if _dtype_kind(df[col].dtype) != kind
        }
        if drift:
            checks.append(
                Check(
                    "schema",
                    Severity.WARN,
                    "dtype drift vs contract: "
                    + ", ".join(f"{c}={a}≠{d}" for c, (a, d) in list(drift.items())[:6]),
                    {"drift": {c: {"actual": a, "declared": d} for c, (a, d) in drift.items()}},
                )
            )
        else:
            checks.append(
                Check("schema", Severity.OK, f"{len(contract.schema)} declared columns present", {})
            )

    # 2. row-count legality
    min_rows = int(contract.legality.get("min_rows", 0))
    if len(df) < min_rows:
        checks.append(
            Check(
                "min_rows",
                Severity.FAIL,
                f"{len(df)} rows < declared floor {min_rows}",
                {"n_rows": len(df), "min_rows": min_rows},
            )
        )
    elif min_rows:
        checks.append(Check("min_rows", Severity.OK, f"{len(df)} rows ≥ {min_rows}", {}))

    # coverage / freshness / timezone need a date column
    dates = _date_series(df, contract.grain)
    if dates is not None and len(dates):
        # 3. timezone — the declared convention, enforced on the read end (qs-eeg)
        checks.append(_timezone_check(contract, df, dates))
        if _axis_tz(dates) is not None:
            # naive copy for coverage/freshness math — declared start / asof are naive.
            # A uniform-tz axis keeps its wall-clock dates; a mixed-offset axis (already
            # FAILed above) is normalized through UTC just to keep the math running.
            if isinstance(dates.dtype, pd.DatetimeTZDtype):
                dates = dates.dt.tz_localize(None)
            else:
                dates = pd.to_datetime(dates, utc=True).dt.tz_localize(None)
    actual_start = str(dates.min().date()) if dates is not None and len(dates) else None
    actual_end = str(dates.max().date()) if dates is not None and len(dates) else None

    # 4. coverage start — the sample should reach back to the declared start
    decl_start = contract.coverage.get("start")
    declared = pd.to_datetime(decl_start, errors="coerce") if decl_start else pd.NaT
    if (
        check_coverage_start
        and decl_start
        and pd.notna(declared)
        and dates is not None
        and len(dates)
    ):
        # a full year of slack: yearly-partitioned samples legitimately start late
        if dates.min() > declared + pd.Timedelta(days=370):
            checks.append(
                Check(
                    "coverage_start",
                    Severity.WARN,
                    f"sample starts {actual_start}, contract declares {decl_start}",
                    {"declared_start": decl_start, "actual_start": actual_start},
                )
            )
        else:
            checks.append(Check("coverage_start", Severity.OK, f"reaches {decl_start}", {}))

    # 5. freshness — rolling datasets must not go stale
    decl_end = str(contract.coverage.get("end", "")).lower()
    sla = contract.freshness_sla_days
    if decl_end == "rolling" and sla is not None and asof is not None:
        if dates is None or not len(dates):
            # staleness is UNKNOWN without parseable dates — silence would read as
            # healthy (a NaT lag compares False against any SLA), so surface it
            checks.append(
                Check(
                    "freshness",
                    Severity.WARN,
                    "no parseable dates in sample — cannot assess freshness",
                    {},
                )
            )
        else:
            asof_ts = pd.Timestamp(asof)
            # dates was normalized to naive above (qs-eeg tz check) — match asof_ts
            # to the same naive convention so the subtraction never mixes aware/naive.
            if asof_ts.tzinfo is not None:
                asof_ts = asof_ts.tz_convert("UTC").tz_localize(None)
            lag = (asof_ts - dates.max()).days
            _append_freshness(checks, lag, sla, actual_end, asof_ts)

    return ContractVerdict(
        id=contract.id,
        verdict=_worst(checks),
        n_rows=len(df),
        actual_start=actual_start,
        actual_end=actual_end,
        checks=checks,
    )


def _append_freshness(
    checks: list[Check], lag: int, sla: int, actual_end: str | None, asof_ts: pd.Timestamp
) -> None:
    if lag > sla:
        checks.append(
            Check(
                "freshness",
                Severity.FAIL,
                f"last obs {actual_end} lags asof {asof_ts.date()} by {lag}d > SLA {sla}d",
                {"lag_days": lag, "sla_days": sla},
            )
        )
    else:
        checks.append(
            Check("freshness", Severity.OK, f"last obs {actual_end}, lag {lag}d ≤ {sla}d", {})
        )
