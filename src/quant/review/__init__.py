"""Cloud Review Loop — PR 评审回流到任意 coding agent 的入口。

Cursor Bugbot / 人类评审 / CI 失败经 GitHub 拉取 → 结构化 inbox → 可执行 ActionPlan。
本地 rubric 对**新模块**强制设计文档、测试、文档链、changelog/网站同步、低耦合高内聚。
模块纪律同 ``quant.docsgov``:stdlib-only、不 import 其他 ``quant.*``。
"""

from __future__ import annotations

from quant.review.inbox import load_inbox, write_inbox
from quant.review.ingest import parse_pr_activity
from quant.review.merge import blocking_ci_failures, merge_allowed
from quant.review.models import ActionItem, ActionPlan, ReviewEvent, ReviewFinding
from quant.review.normalize import normalize_events
from quant.review.plan import plan_actions
from quant.review.rubric import check_rubric
from quant.review.sync import sync_pr

__all__ = [
    "ActionItem",
    "ActionPlan",
    "ReviewEvent",
    "ReviewFinding",
    "blocking_ci_failures",
    "check_rubric",
    "load_inbox",
    "merge_allowed",
    "normalize_events",
    "parse_pr_activity",
    "plan_actions",
    "sync_pr",
    "write_inbox",
]
