"""Does the state fire *before* the pain — and does it do so in markets it never saw?

This is the cheap gate that runs before any backtest. The previous 逃顶 campaign
(``research/top_detection_milestone.md``) established why: three of its five
states were rejected not because the overlay was badly tuned but because the
state simply did not line up with the losses — one fired a median of 84 trading
days *after* the peak, another covered the worst drawdown days at exactly the
unconditional base rate. No amount of position-sizing arithmetic can rescue a
state that is not there when it hurts, so measure that first and cheaply.

What is new here versus that campaign is the **sampling unit**. Scoring a state
on calendar time in one market means the study contains two or three crises, and
the repo's standard purged split only ever tests the back half of the sequence —
which is how a US panel running 2004-2026 ended up never scoring 2008 at all.
Anchoring on crisis *events*, pooled across markets, fixes both: every market
contributes its own crashes, and holding out a market makes all of that market's
crises genuinely out-of-sample.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS = 252


@dataclass(frozen=True)
class CrisisEvent:
    """One peak-to-trough episode in one market."""

    market: str
    peak: pd.Timestamp
    trough: pd.Timestamp
    depth: float  # negative, e.g. -0.55

    @property
    def duration_days(self) -> int:
        return int(np.busday_count(self.peak.date(), self.trough.date()))


def find_events(close: pd.Series, market: str, *, min_depth: float = 0.20) -> list[CrisisEvent]:
    """Every running-max followed by a fall of at least ``min_depth`` before a new high.

    Deliberately mechanical: the episode list must not be a curated set of famous
    crashes, or the study inherits the curator's hindsight. Famous crashes are
    only used afterwards, as a check that the mechanism found them.
    """
    prices = close.dropna().astype("float64")
    events: list[CrisisEvent] = []
    running_max, peak_date = -np.inf, None
    for date, value in prices.items():
        if value >= running_max:
            if peak_date is not None:
                leg = prices.loc[peak_date:date]
                depth = float(leg.min() / running_max - 1.0)
                if depth <= -abs(min_depth):
                    events.append(CrisisEvent(market, pd.Timestamp(peak_date), leg.idxmin(), depth))
            running_max, peak_date = float(value), date
    # the market may still be inside an unrecovered drawdown at the end of the sample
    if peak_date is not None:
        leg = prices.loc[peak_date:]
        depth = float(leg.min() / running_max - 1.0)
        if depth <= -abs(min_depth):
            events.append(CrisisEvent(market, pd.Timestamp(peak_date), leg.idxmin(), depth))
    return events


def pain_lift(
    state: pd.Series, returns: pd.Series, *, quantile: float = 0.10, basis: str = "loss"
) -> tuple[float, float]:
    """``(coverage, lift)`` of the worst decile of days. Lift 1.0 = no information.

    ``basis`` decides what "painful" means, and the two answers are genuinely
    different questions:

    * ``"loss"`` — the worst decile of daily *returns*: the days on which money
      is actually lost. This is what a cash allocation is paid for.
    * ``"drawdown"`` — the decile of days sitting deepest *below the high-water
      mark*. This is a state of being, not an event: after a crash the drawdown
      stays deep all through the recovery, so most "deep drawdown" days are days
      the market is rising.

    The distinction is not academic. A clairvoyant state that is on for exactly
    the crash and off everywhere else scores a lift above 3 on the loss basis and
    barely above 1 on the drawdown basis, because it correctly declines to sit in
    cash through the rebound. Conversely a trailing rule like the 200-day average
    scores spectacularly on the drawdown basis largely by staying out for the
    whole depressed stretch, recovery included. Reporting only the drawdown basis
    therefore flatters lagging indicators and penalises timely ones — so this
    defaults to ``"loss"`` and the callers report both.
    """
    if basis not in {"loss", "drawdown"}:
        raise ValueError("basis must be 'loss' or 'drawdown'")
    clean = returns.fillna(0.0)
    if basis == "loss":
        measure = clean
    else:
        equity = (1.0 + clean).cumprod()
        measure = equity / equity.cummax() - 1.0
    painful = measure <= measure.quantile(quantile)
    on = (state.reindex(returns.index).fillna(0.0) > 0).astype(bool)
    base = float(on.mean())
    coverage = float(on[painful].mean()) if bool(painful.any()) else float("nan")
    return coverage, (coverage / base if base > 0 else float("nan"))


def lead_times(
    state: pd.Series, events: list[CrisisEvent], *, threshold: float = 0.5
) -> pd.DataFrame:
    """Trading days between the state first crossing ``threshold`` and each peak.

    Negative = the state was already on before the market topped (useful).
    Positive = it only came on after the fall started, which makes it a
    coincident bear-market indicator; the naive volatility baselines are already
    that, for free, so such a state has nothing to add.
    """
    armed = state.dropna()
    armed = armed[armed >= threshold]
    rows = []
    for event in events:
        window = armed.loc[: event.peak]
        # the activation that matters is the current episode's, not one from a
        # previous cycle: require it inside the year running up to the peak
        recent = window[window.index >= event.peak - pd.Timedelta(days=365)]
        if len(recent):
            lead = -float(np.busday_count(recent.index[0].date(), event.peak.date()))
        else:
            after = armed.loc[event.peak :]
            lead = (
                float(np.busday_count(event.peak.date(), after.index[0].date()))
                if len(after)
                else float("nan")
            )
        rows.append(
            {
                "market": event.market,
                "peak": event.peak,
                "depth": event.depth,
                "lead_days": lead,
                "fired_before_peak": lead < 0,
            }
        )
    return pd.DataFrame(rows)


def conditional_forward(
    state: pd.Series, returns: pd.Series, *, horizons: tuple[int, ...] = (21, 63, 126)
) -> pd.DataFrame:
    """Forward return statistics on state-on days versus state-off days.

    Reports the median *and* the 5th percentile on purpose. The previous
    campaign's sharpest lesson was that a supply/issuance signal moved the left
    tail hard (5th percentile of forward 126d returns -34.9% vs -2.9%) while
    leaving the median untouched — meaning it was real, but that scaling exposure
    linearly by it was a structurally losing way to express it. If the tail moves
    and the median does not, the correct expression is convexity, not a haircut.
    """
    aligned = state.reindex(returns.index)
    on = aligned >= 0.5
    rows = []
    for horizon in horizons:
        forward = (
            returns.fillna(0.0).rolling(horizon).sum().shift(-horizon)
        )  # forward, hence negative shift
        for label, mask in (("on", on), ("off", ~on & aligned.notna())):
            sample = forward[mask].dropna()
            rows.append(
                {
                    "horizon": horizon,
                    "state": label,
                    "n": len(sample),
                    "mean": float(sample.mean()) if len(sample) else float("nan"),
                    "median": float(sample.median()) if len(sample) else float("nan"),
                    "p05": float(sample.quantile(0.05)) if len(sample) else float("nan"),
                }
            )
    return pd.DataFrame(rows)


def event_profile(
    state: pd.Series, events: list[CrisisEvent], *, pre: int = 252, post: int = 252, step: int = 21
) -> pd.DataFrame:
    """Average state level in windows around each peak, pooled over events.

    The shape of this profile is the whole answer. A useful top state ramps up
    over the months *before* day 0 and is already high at the peak. A useless one
    is flat before and spikes after, which is what a volatility measure does by
    construction.
    """
    series = state.dropna()
    rows = []
    for offset in range(-pre, post + 1, step):
        values = []
        for event in events:
            target = event.peak + pd.Timedelta(days=int(offset * 365 / TRADING_DAYS))
            window = series.loc[:target].tail(1)
            if len(window):
                values.append(float(window.iloc[0]))
        rows.append(
            {
                "offset_days": offset,
                "n_events": len(values),
                "mean_state": float(np.mean(values)) if values else float("nan"),
            }
        )
    return pd.DataFrame(rows)
