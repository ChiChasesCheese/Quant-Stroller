"""Deterministic scout triage rubric — testable judgment core (ADR-0005 / G2.3).

Python owns the rails; this module is the **default, hermetic** judge that a
scheduled agent (Prefect / cron) can call without an LLM. Checks:

1. **bd dedup** — open ticket title collision → reject
2. **scoreboard saturation** — crowded families / keywords → reject
3. **formula_space** — published formula archive → reject (archived, not chased)
4. **tooling** — framework/SDK without testable alpha → reject
5. **small-capacity thesis** — tier-1 buckets (capacity / data / structure) → accept

Context is injected (:class:`RubricContext`); zero network, zero ledger I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from quant.scout.backlog import BACKLOG_MODULES

#: for-agents crowding list + formula archive bucket.
DEFAULT_SATURATED_FAMILIES: frozenset[str] = frozenset(
    {
        "pairs",
        "pair trading",
        "stat arb",
        "tsmom",
        "time-series momentum",
        "trend following",
        "turn-of-month",
        "turn of month",
    }
)

_TOOLING_MARKERS: frozenset[str] = frozenset(
    {
        "awesome-",
        " trading framework",
        "backtest framework",
        " trading sdk",
        "sdk wrapper",
        "client library",
        "dashboard",
        "boilerplate",
    }
)

_BUCKET_MODULE: dict[str, str] = {
    "data_axis": "data",
    "capacity_niche": "strategy-research",
    "structure_window": "strategy-research",
    "who_knows_what": "strategy-research",
    "execution": "deployment",
    "formula_space": "strategy-research",
}

_BUCKET_PRIORITY: dict[str, int] = {
    "data_axis": 1,
    "capacity_niche": 1,
    "structure_window": 1,
    "who_knows_what": 2,
    "execution": 2,
}

_TIER1_BUCKETS: frozenset[str] = frozenset({"data_axis", "capacity_niche", "structure_window"})


@dataclass(frozen=True, slots=True)
class RubricContext:
    """Injected world-state for hermetic rubric scoring."""

    open_ticket_titles: frozenset[str] = frozenset()
    saturated_families: frozenset[str] = DEFAULT_SATURATED_FAMILIES


@dataclass(frozen=True, slots=True)
class RubricScore:
    """Outcome of :func:`score_idea` — maps 1:1 onto a :class:`~quant.scout.triage.Verdict`."""

    decision: str  # accept | reject | hold
    rationale: str
    priority: int | None = None
    module: str | None = None
    title: str = ""
    checks: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "rationale": self.rationale,
            "priority": self.priority,
            "module": self.module,
            "title": self.title,
            "checks": dict(self.checks),
        }


def _blob(idea: dict[str, Any]) -> str:
    parts = (
        str(idea.get("title", "")),
        str(idea.get("summary", "")),
        str(idea.get("bucket", "")),
        str(idea.get("source", "")),
    )
    return " ".join(parts).lower()


def _is_tooling(idea: dict[str, Any], text: str) -> bool:
    if str(idea.get("source", "")) != "github":
        return False
    title = str(idea.get("title", "")).lower()
    if "awesome-" in title:
        return True
    return any(marker in text for marker in _TOOLING_MARKERS)


def _is_saturated(text: str, families: frozenset[str]) -> bool:
    return any(fam.lower() in text for fam in families if fam)


def _ticket_title(idea: dict[str, Any], bucket: str) -> str:
    raw = str(idea.get("title", "")).strip() or "untitled idea"
    # Keep titles short enough for bd; prefix with bucket hint for humans.
    prefix = {
        "data_axis": "Data:",
        "capacity_niche": "Capacity:",
        "structure_window": "Structure:",
        "who_knows_what": "Signal:",
        "execution": "Exec:",
    }.get(bucket, "Scout:")
    body = raw if len(raw) <= 72 else raw[:69] + "..."
    return f"{prefix} {body}"


def score_idea(idea: dict[str, Any], *, ctx: RubricContext | None = None) -> RubricScore:
    """Score one raw-idea dict into an accept/reject/hold decision.

    Order is fail-fast: tooling / formula / bd-dup / saturated → reject;
    tier-1 / tier-2 buckets → accept; else hold (human/LLM follow-up).
    """
    ctx = ctx or RubricContext()
    bucket = str(idea.get("bucket", "") or "formula_space")
    title = str(idea.get("title", "")).strip()
    text = _blob(idea)
    checks = {
        "tooling": False,
        "formula_archive": False,
        "bd_dup": False,
        "saturated": False,
        "small_capital": False,
    }

    if _is_tooling(idea, text):
        checks["tooling"] = True
        return RubricScore(
            decision="reject",
            rationale="工具/SDK/框架仓,非可测 alpha(tooling)",
            checks=checks,
        )

    if bucket == "formula_space":
        checks["formula_archive"] = True
        return RubricScore(
            decision="reject",
            rationale="公式空间(formula_space)存档档:发表即衰减,不主动追",
            checks=checks,
        )

    if title and title in ctx.open_ticket_titles:
        checks["bd_dup"] = True
        return RubricScore(
            decision="reject",
            rationale=f"bd 已有同名票,去重拒绝: {title}",
            checks=checks,
        )

    if _is_saturated(text, ctx.saturated_families):
        checks["saturated"] = True
        return RubricScore(
            decision="reject",
            rationale="scoreboard/选题铁律饱和方向(pairs/tsmom/turn-of-month 等)",
            checks=checks,
        )

    if bucket in _BUCKET_PRIORITY:
        module = _BUCKET_MODULE.get(bucket, "strategy-research")
        if module not in BACKLOG_MODULES:
            module = "strategy-research"
        checks["small_capital"] = bucket in _TIER1_BUCKETS
        return RubricScore(
            decision="accept",
            rationale=(
                f"rubric accept: bucket={bucket} "
                f"({'小容量/新数据/结构窗' if checks['small_capital'] else '次级信号'})"
            ),
            priority=_BUCKET_PRIORITY[bucket],
            module=module,
            title=_ticket_title(idea, bucket),
            checks=checks,
        )

    return RubricScore(
        decision="hold",
        rationale=f"rubric 无法判定 bucket={bucket!r},留 hold 待人工/LLM",
        checks=checks,
    )
