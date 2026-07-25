"""Incubation 第三闸:唯一消耗真实日历时间的闸门。

来源:Kevin Davey(冠军期货交易者)Strategy Factory 方法论的视频蒸馏
(research/video_scout/kevin_davey.md,2026-07-10)对照本仓闸门体系发现的
结构性缺口——purged-CV / DSR / PBO / honesty battery 全是**重采样**闸:它们
在同一段历史上折叠出伪 OOS,一次会话内全部跑完。Davey 的 incubation 是不可
替代的第三类证据:**决策之后**的时间里,策略在 paper track(``research/
paper_track.py`` 的 LiveEngine 全链路重放)上真实地活了 ``min_days`` 天且实现
Sharpe 达标。重采样闸防"过拟合历史",incubation 防"历史本身已经过期"。

用法:``promote(..., incubation_returns={name: paper_returns_since_decision})``
—— ``confirmed``(research AND execution)语义不变;新增 ``deployable`` =
confirmed AND incubation.passed。没有 incubation track 的候选永远
``deployable=False``:回测确认只是入场券,不是部署许可。

Papertrack feed(qs-av1):``register_confirmed`` → daily ``run_track`` /
``write_paper_returns`` → ``feed_incubation_from_papertrack(name, since)`` →
``incubation_returns=``。kuuy「dry-run-ready」= confirmed 已挂 papertrack,
**不是**第四密封类型。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class IncubationVerdict:
    """孵化期判决:真实天数够不够、实现 Sharpe 达不达标。"""

    passed: bool
    days_elapsed: int
    required_days: int
    sharpe: float
    min_sharpe: float
    reason: str  # "" when passed; else the first failed criterion


def incubation_gate(
    paper_returns: pd.Series,
    *,
    min_days: int = 90,
    min_sharpe: float = 0.0,
    periods_per_year: int = 252,
) -> IncubationVerdict:
    """Judge a post-decision paper-track return stream.

    ``paper_returns`` must be the realized (LiveEngine-replayed) daily returns
    recorded AFTER the promotion decision — feeding it in-sample history defeats
    the entire point of the gate. ``min_days`` is calendar days between the first
    and last observation (Davey: 3-6 个月), not row count, so sparse tracks don't
    game it.
    """
    r = paper_returns.dropna()
    if r.empty:
        return IncubationVerdict(False, 0, min_days, float("nan"), min_sharpe, "empty track")
    idx = pd.DatetimeIndex(r.index)
    days = int((idx.max() - idx.min()).days)
    sd = float(r.std())
    sharpe = float(r.mean() / sd * np.sqrt(periods_per_year)) if sd > 0 else 0.0
    if days < min_days:
        return IncubationVerdict(
            False, days, min_days, sharpe, min_sharpe, f"only {days} days < {min_days} days"
        )
    if sharpe < min_sharpe:
        return IncubationVerdict(
            False,
            days,
            min_days,
            sharpe,
            min_sharpe,
            f"realized sharpe {sharpe:.2f} < {min_sharpe:.2f}",
        )
    return IncubationVerdict(True, days, min_days, sharpe, min_sharpe, "")
