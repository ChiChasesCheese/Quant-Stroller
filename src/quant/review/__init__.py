"""Cloud Review Loop — PR 评审回流到任意 coding agent 的入口。

Cursor Bugbot / 人类评审 / CI 失败经 GitHub 拉取 → 结构化 inbox → 可执行 ActionPlan。
模块纪律同 ``quant.docsgov``:stdlib-only、不 import 其他 ``quant.*``。

qs-6yyk.4:``check_rubric``(本地新模块结构闸)随 ``quant.review.rubric`` 一起删除
——审计发现零消费者(未接入 CI/pre-push,只有 review 自己的测试在跑)。
"""

from __future__ import annotations

from quant.review.inbox import load_inbox, write_inbox
from quant.review.ingest import parse_pr_activity
from quant.review.merge import blocking_ci_failures, merge_allowed
from quant.review.models import ActionItem, ActionPlan, ReviewEvent, ReviewFinding
from quant.review.normalize import normalize_events
from quant.review.plan import plan_actions
from quant.review.sync import sync_pr

__all__ = [
    "ActionItem",
    "ActionPlan",
    "ReviewEvent",
    "ReviewFinding",
    "blocking_ci_failures",
    "load_inbox",
    "merge_allowed",
    "normalize_events",
    "parse_pr_activity",
    "plan_actions",
    "sync_pr",
    "write_inbox",
]
