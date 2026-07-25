"""ReportCard — ledger → desk summary fields aligned with DecayReport narrative.

One projection so ideas / scoreboard / decay evidence do not invent a second vocabulary
(spec §5): ``mechanism`` · ``who_loses`` · ``n_trials`` · ``blocked_by`` · ``next_action``.
Pure function over a ledger (or scoreboard) row dict — no I/O, no network.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReportCard:
    """Desk-facing summary card; field names match :class:`~quant.experiment.decay_monitor.DecayReport`
    where they overlap so UI copy stays one dialect."""

    mechanism: str
    who_loses: str
    n_trials: int
    blocked_by: tuple[str, ...]
    next_action: str
    family: str = ""
    verdict: str = ""
    # deployable = confirmed AND incubation.passed (CONTEXT.md); None when unknown.
    deployable: bool | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "verdict": self.verdict,
            "mechanism": self.mechanism,
            "who_loses": self.who_loses,
            "n_trials": self.n_trials,
            "blocked_by": list(self.blocked_by),
            "next_action": self.next_action,
            "deployable": self.deployable,
        }


def _as_str(row: Mapping[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        val = row.get(key)
        if val is None:
            continue
        text = str(val).strip()
        if text and text.lower() not in {"nan", "none", "-"}:
            return text
    return default


def _blocked_tuple(row: Mapping[str, Any]) -> tuple[str, ...]:
    raw = row.get("blocked_by")
    if raw is None or (isinstance(raw, float) and raw != raw):  # NaN
        return ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(x) for x in raw if str(x) and str(x) != "-")
    text = str(raw).strip()
    if not text or text == "-":
        return ()
    return tuple(part.strip() for part in text.split(",") if part.strip() and part.strip() != "-")


def _n_trials(row: Mapping[str, Any]) -> int:
    for key in ("cum_trials", "n_trials", "n_runs"):
        val = row.get(key)
        if val is None:
            continue
        try:
            return int(val)
        except (TypeError, ValueError):
            continue
    return 0


def _as_bool(row: Mapping[str, Any], *keys: str) -> bool | None:
    for key in keys:
        val = row.get(key)
        if val is None or (isinstance(val, float) and val != val):  # NaN
            continue
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        text = str(val).strip().lower()
        if text in {"true", "1", "yes"}:
            return True
        if text in {"false", "0", "no"}:
            return False
    return None


def _next_action(
    verdict: str,
    blocked: tuple[str, ...],
    *,
    deployable: bool | None = None,
    confirmed: bool | None = None,
) -> str:
    v = verdict.upper()
    if deployable is True:
        return "OK — deployable (incubation passed)"
    if deployable is False and (confirmed is True or v == "PASS"):
        return "continue papertrack incubation"
    if v == "PASS":
        return "OK — continue track"
    if blocked:
        return f"archive REJECT — blocked by {', '.join(blocked)}"
    if v in {"FAIL", "REJECT"}:
        return "archive REJECT — gate failed"
    return "inspect — verdict unclear"


def _who_loses(verdict: str, blocked: tuple[str, ...], mechanism: str) -> str:
    v = verdict.upper()
    if v == "PASS":
        return "no material decay" if not mechanism else f"edge claim holds ({mechanism})"
    if blocked:
        return f"gates: {', '.join(blocked)}"
    if v in {"FAIL", "REJECT"}:
        return "gate failed"
    return "unknown"


def report_card_from_row(row: Mapping[str, Any]) -> ReportCard:
    """Project one ledger / scoreboard row into a :class:`ReportCard`.

    ``mechanism`` prefers ``meta.mechanism`` (when ``meta`` is a mapping) then a top-level
    ``mechanism`` column. ``who_loses`` / ``next_action`` follow DecayReport tone so desk
    middle-column copy does not fork.
    """
    meta = row.get("meta")
    mechanism = ""
    if isinstance(meta, Mapping):
        mechanism = _as_str(meta, "mechanism")
    if not mechanism:
        mechanism = _as_str(row, "mechanism")

    verdict = _as_str(row, "verdict")
    blocked = _blocked_tuple(row)
    deployable = _as_bool(row, "deployable")
    confirmed = _as_bool(row, "confirmed")
    # Prefer an explicit next_action (e.g. joined from a DecayReport projection).
    next_action = _as_str(row, "next_action") or _next_action(
        verdict, blocked, deployable=deployable, confirmed=confirmed
    )
    who = _as_str(row, "who_loses") or _who_loses(verdict, blocked, mechanism)

    return ReportCard(
        family=_as_str(row, "family"),
        verdict=verdict,
        mechanism=mechanism or "(unspecified)",
        who_loses=who,
        n_trials=_n_trials(row),
        blocked_by=blocked,
        next_action=next_action,
        deployable=deployable,
    )
