"""Combine the individual crisis axes into one exposure decision.

The output is deliberately a **continuous cash ratio**, not a binary call. The
source material makes the case for this better than any backtest could: Ken
Fisher, having read the 2002 bottom off a genuinely good indicator set, moved
back to an aggressive stance in June and the market did not bottom until
October — he ate five months of losses and later called the timing a mistake.
Turning-point *dates* are not reliably knowable even when the *regime* read is
right, so the deliverable has to tolerate being months early or late.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

#: A composite read is only emitted when at least this many axes are observable.
#: Fewer than three and the "composite" is one noisy axis wearing a hat.
MIN_AXES = 3


@dataclass(frozen=True)
class CrisisComponents:
    """Named axes, split by family. Values are ``(dates,)`` states in ``[0, 1]``.

    ``top`` axes score 1 when the market looks like a top (de-risk); ``bottom``
    axes score 1 when it looks like a bottom (re-risk). Keeping them in separate
    dicts is the whole point — the two families are not symmetric, they fire at
    different times, and the 2002 episode says the bottom side is the one where
    a mistake is expensive.
    """

    top: dict[str, pd.Series] = field(default_factory=dict)
    bottom: dict[str, pd.Series] = field(default_factory=dict)

    def frame(self, dates: pd.DatetimeIndex) -> pd.DataFrame:
        """All axes aligned onto ``dates``, columns prefixed by family."""
        cols = {f"top.{k}": v for k, v in self.top.items()}
        cols |= {f"bottom.{k}": v for k, v in self.bottom.items()}
        if not cols:
            return pd.DataFrame(index=dates)
        aligned = {
            k: v.reindex(dates.union(v.index)).ffill().reindex(dates) for k, v in cols.items()
        }
        return pd.DataFrame(aligned, index=dates)


def crisis_state(
    components: CrisisComponents,
    dates: pd.DatetimeIndex,
    *,
    bottom_weight: float = 1.0,
    min_axes: int = MIN_AXES,
) -> pd.Series:
    """Net de-risk state in ``[0, 1]``: 1 = maximum caution, 0 = fully risk-on.

    Equal-weighted within each family. Equal weights are a choice, not laziness:
    with ~40 crisis events in the whole sample there is no honest way to fit
    axis weights without spending the entire degrees-of-freedom budget on it,
    and the prior campaign's post-mortem is explicit that fitted overlays are
    where this kind of study goes to die.
    """
    frame = components.frame(dates)
    top_cols = [c for c in frame.columns if c.startswith("top.")]
    bottom_cols = [c for c in frame.columns if c.startswith("bottom.")]

    top = frame[top_cols].mean(axis=1) if top_cols else pd.Series(0.0, index=dates)
    bottom = frame[bottom_cols].mean(axis=1) if bottom_cols else pd.Series(0.0, index=dates)
    observed = frame.notna().sum(axis=1)

    net = (top.fillna(0.0) - bottom_weight * bottom.fillna(0.0)).clip(0.0, 1.0)
    return net.where(observed >= min_axes).rename("crisis_state")


def family_scores(
    components: CrisisComponents, dates: pd.DatetimeIndex
) -> tuple[pd.Series, pd.Series]:
    """``(top_score, bottom_score)``, each the equal-weighted mean of its family."""
    frame = components.frame(dates)
    top_cols = [c for c in frame.columns if c.startswith("top.")]
    bottom_cols = [c for c in frame.columns if c.startswith("bottom.")]
    top = frame[top_cols].mean(axis=1) if top_cols else pd.Series(0.0, index=dates)
    bottom = frame[bottom_cols].mean(axis=1) if bottom_cols else pd.Series(0.0, index=dates)
    return top.rename("top_score"), bottom.rename("bottom_score")


def latched_state(
    components: CrisisComponents,
    dates: pd.DatetimeIndex,
    *,
    enter: float = 0.30,
    exit_: float = 0.30,
    max_hold_days: int = 504,
    graded: bool = False,
) -> pd.Series:
    """A defensive **regime** that persists, rather than a memoryless reading.

    The memoryless composite has a defect that is structural, not a tuning
    problem: the top axes are built from calm — compressed volatility, shallow
    drawdowns, an unbroken advance — so the moment the market actually breaks,
    they switch off. Used directly as an exposure rule that means de-risking
    during the melt-up and then re-risking straight into the crash, which is
    worse than doing nothing.

    The source describes a regime, not a reading. Fisher called the top in
    January 2000 and stayed defensive until 2002 — through a February in which
    tech kept ripping and his clients told him so. So: **enter** defensive when
    the top family crosses ``enter``, and stay there until the bottom family
    crosses ``exit_``.

    ``max_hold_days`` is his own bear-duration rule (few bear markets outlast two
    years) acting as a dead-man's switch, so a latch can never be held forever by
    a bottom signal that refuses to arrive.

    The three constants are pre-declared and shared across every market; they are
    not fitted per market, and they count toward ``n_trials``.

    ``graded`` changes the output from a 0/1 flag to the **strength of the top
    reading that armed the latch** (its running maximum while held). The binary
    form throws that information away, and it throws away more than it looks:
    a binary state is invariant to any curvature applied downstream, because
    ``0**k == 0`` and ``1**k == 1``. So with a binary latch the question "should
    the cash mapping be convex" is not merely unanswered, it is unaskable. The
    graded form also matches the source better — Fisher moved to 30% cash, not
    to zero equity, and how far you step back should reflect how strong the
    reading was.
    """
    top, bottom = family_scores(components, dates)
    top_values = top.fillna(0.0).to_numpy()
    top_on = top_values >= enter
    bottom_on = (bottom.fillna(0.0) >= exit_).to_numpy()
    observed = components.frame(dates).notna().sum(axis=1).to_numpy()

    out = np.zeros(len(dates), dtype="float64")
    latched, held, strength = False, 0, 0.0
    for i in range(len(dates)):
        if latched:
            held += 1
            strength = max(strength, float(top_values[i]))
            if bottom_on[i] or held >= max_hold_days:
                latched, held, strength = False, 0, 0.0
        elif top_on[i] and observed[i] >= MIN_AXES:
            latched, held, strength = True, 0, float(top_values[i])
        out[i] = (strength if graded else 1.0) if latched else 0.0
    name = "latched_state_graded" if graded else "latched_state"
    return pd.Series(out, index=dates, name=name).where(
        pd.Series(observed, index=dates) >= MIN_AXES
    )


def cash_ratio(
    state: pd.Series,
    *,
    floor: float = 0.0,
    cap: float = 0.6,
    unknown: float = 0.0,
    curvature: float = 1.0,
) -> pd.Series:
    """Map the state onto a cash weight in ``[floor, cap]``.

    ``cap`` defaults to 0.6 rather than 1.0 on purpose. Going to 100% cash is a
    bet that the turning point is knowable to the week; the source's own worked
    example is a man who got the regime right and still put 60% in value and
    only 30% in cash. ``unknown`` is what an un-warmed-up or unobservable state
    maps to — 0.0, i.e. a data gap never de-risks you by accident.

    ``curvature`` bends the mapping: ``1.0`` is linear, ``>1`` convex (only a
    near-maximal state moves much cash), ``<1`` concave (a mild warning already
    costs exposure). It exists because the previous campaign's post-mortem
    identified the shape of the mapping as the thing that killed a signal that
    was actually real: an issuance state moved the 5th percentile of forward
    126-day returns from -2.9% to -34.9% while leaving the *median* untouched.
    Scaling exposure linearly against a signal like that means paying a premium
    on every single active day for insurance that only pays in the tail — a
    structural loss measured by Sharpe, however right the signal is. If a state
    orders the tail and not the centre, a convex mapping is the honest
    expression, and ``research/crisis/convexity_e2e.py`` is where that claim is
    tested rather than assumed.
    """
    if not floor <= cap:
        raise ValueError("floor must not exceed cap")
    if curvature <= 0:
        raise ValueError("curvature must be positive")
    shaped = state.clip(0.0, 1.0) ** curvature
    return (floor + (cap - floor) * shaped).fillna(unknown).rename("cash_ratio")
