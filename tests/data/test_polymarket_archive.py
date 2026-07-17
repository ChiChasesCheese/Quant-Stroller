"""归档 planner:resolved 已归档=冻结跳过;active 永远重拉;resolved 缺失=拉一次。"""

from __future__ import annotations

import pandas as pd

from scripts.polymarket_archive import PullTask, plan_price_pulls


def _markets() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "slug": ["dead-archived", "dead-new", "alive"],
            "token_id_yes": ["t1", "t2", "t3"],
            "closed": [True, True, False],
            "volume": [50_000.0, 50_000.0, 50_000.0],
        }
    )


def test_planner_freeze_resolved_always_refresh_active() -> None:
    tasks = plan_price_pulls(_markets(), archived={"t1"})
    assert PullTask("t1", "dead-archived", True) not in tasks  # 冻结
    assert PullTask("t2", "dead-new", True) in tasks
    assert PullTask("t3", "alive", False) in tasks
    assert len(tasks) == 2
