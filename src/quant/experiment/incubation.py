"""Incubation, the third gate: the only gate that consumes real calendar time.

Source: a video distillation of Kevin Davey's (champion futures trader) Strategy Factory
methodology (research/video_scout/kevin_davey.md, 2026-07-10), which exposed a structural gap
when compared with this repo's gate system -- purged-CV / DSR / PBO / honesty battery are all
**resampling** gates: they fold a pseudo-OOS out of the same stretch of history and all finish
within one session. Davey's incubation is an irreplaceable third kind of evidence: over time
**after the decision**, the strategy really lives ``min_days`` days on the paper track (the
full-chain LiveEngine replay in ``research/paper_track.py``) with realized Sharpe meeting the bar.
Resampling gates guard against "overfitting history"; incubation guards against "history itself
having gone stale".

Usage: ``promote(..., incubation_returns={name: paper_returns_since_decision})``
-- the ``confirmed`` (research AND execution) semantics are unchanged; the new ``deployable`` =
confirmed AND incubation.passed. A candidate without an incubation track is always
``deployable=False``: backtest confirmation is only an entry ticket, not a deployment permit.

Papertrack feed (qs-av1): ``register_confirmed`` -> daily ``run_track`` /
``write_paper_returns`` -> ``feed_incubation_from_papertrack(name, since)`` ->
``incubation_returns=``. kuuy "dry-run-ready" = confirmed and already attached to papertrack,
**not** a fourth sealed type.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class IncubationVerdict:
    """Incubation verdict: are there enough real days, and does realized Sharpe meet the bar."""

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
    and last observation (Davey: 3-6 months), not row count, so sparse tracks don't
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
