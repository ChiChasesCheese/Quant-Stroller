"""Index reconstitution *flow* events: add / delete streams from PIT membership snapshots.

This is the event-driven twin of :mod:`quant.alpha.fundamental_events`. Where that module turns a
fundamentals record frame into a strictly-causal SUE panel, this one turns a *point-in-time index
membership* panel into an add/delete **event stream** and then a (date x code) signal a
cross-sectional book can trade.

The mechanism is the classic **index effect**. When an index provider reconstitutes a benchmark,
every fund tracking that index is forced to buy the *additions* and sell the *deletions* on/around
the effective date — a large, price-insensitive, calendar-driven flow. That transient demand
pushes additions up and deletions down over the reconstitution window; once the passive flow is
exhausted, the pressure often *reverses* (the "deletion reversal" mean-reversion is the cleaner,
less-crowded half — you are the liquidity provider to a forced seller).

Two things are easy to get wrong and are pinned by the unit tests:

1. **Causality.** An event on date ``t`` is ``membership[t]`` vs ``membership[t-1]`` — a first
   difference, never a look at ``t+1``. We only have *effective*-date membership snapshots (not the
   earlier announcement date), so we trade *from the effective date onward*, which is the
   conservative side: no announcement front-running is assumed. The signal on date ``t`` reads only
   rows ``<= t``, so it survives the harness truncation-invariance gate.

2. **Shortability.** A-shares forbid single-name shorts, so the deletion *pressure* leg (short the
   deletion while it is being dumped) is US-only. The A-share-deployable expression is long-only:
   long the additions during the flow window **plus** long the deletions during a *later* reversal
   window (buy after the forced selling is done). Choose the legs via ``short_deletions`` /
   ``deletion_reversal`` so the same construction serves both a shortable (US) and a no-short
   (A-share) venue — the harness ``trade_mode_gate`` then passes for ``market='cn.stock'``.
"""

from __future__ import annotations

import pandas as pd


def membership_panel(components: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Long-format PIT constituents ``[date, code]`` -> daily boolean (date x code) membership.

    ``components`` lists, per rebalance snapshot ``date``, the ``code`` of every index member on
    that date (the fornax ``components_<index>.parquet`` schema). We pivot to a sparse snapshot
    panel, forward-fill membership between rebalances onto the daily ``dates`` grid, and fill the
    pre-first-snapshot head as non-member. The result is strictly causal: membership on day ``t``
    is decided by the most recent snapshot at or before ``t``, never a future one.
    """
    if components.empty:
        return pd.DataFrame(False, index=dates, columns=pd.Index([], dtype=object))
    comp = components.copy()
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    snapshots = (
        comp.assign(_member=1.0)
        .pivot_table(index="date", columns="code", values="_member", fill_value=0.0)
        .sort_index()
    )
    # carry float membership forward between rebalances (avoids the object-dtype fillna downcast),
    # then threshold back to bool — pre-first-snapshot rows fill 0.0 (non-member).
    filled = snapshots.reindex(snapshots.index.union(dates)).ffill().reindex(dates).fillna(0.0)
    return filled > 0.5


def reconstitution_events(membership: pd.DataFrame) -> pd.DataFrame:
    """Daily add (``+1``) / delete (``-1``) / no-change (``0``) event panel from membership.

    A first difference of the boolean membership panel: ``+1`` on the day a code enters the index
    (``False -> True``), ``-1`` on the day it leaves (``True -> False``). The first row has no prior
    to difference against and is defined as all-zero (no phantom events at the sample edge). Reads
    only ``membership[t]`` and ``membership[t-1]`` — strictly causal, truncation-invariant.
    """
    if membership.empty:
        return membership.astype(float)
    m = membership.astype(float).fillna(0.0)
    delta = m.diff()
    delta.iloc[0] = 0.0
    return delta.fillna(0.0)


def _active_window(flags: pd.DataFrame, hold: int, lag: int) -> pd.DataFrame:
    """Boolean panel: True where a ``flags`` event fell in the trailing window ``[t-lag-hold+1,
    t-lag]``. ``lag`` shifts the window later (the reversal delay); ``hold`` is its length. Uses a
    backward-looking rolling max on a past-shifted panel — reads only rows ``<= t``."""
    shifted = flags.shift(lag) if lag else flags
    active = shifted.rolling(hold, min_periods=1).max()
    return active.fillna(0.0) > 0.0


def index_flow_signal(
    bundle: dict[str, pd.DataFrame],
    *,
    hold: int = 20,
    short_deletions: bool = True,
    deletion_reversal: bool = False,
    reversal_lag: int = 20,
    reversal_hold: int = 60,
) -> pd.DataFrame:
    """Cross-sectional index-effect weights from a ``{"close", "membership"}`` bundle.

    Legs (each an equal-weight sleeve, combined then L1-normalized to unit gross per day):

    * **long additions** (always on): buy names during the ``hold``-day flow window after they
      enter the index — the passive-buy pressure leg.
    * **short deletions** (``short_deletions``, shortable venues only): short names during their
      ``hold``-day flow window after leaving — the passive-sell pressure leg. Turn OFF for
      A-shares (no single-name short); the harness enforces/gates this via ``market='cn.stock'``.
    * **deletion reversal** (``deletion_reversal``): *long* deletions during a later window
      ``[event+reversal_lag, event+reversal_lag+reversal_hold]`` — provide liquidity to the forced
      seller and harvest the post-flow mean reversion. This is the A-share-deployable deletion leg.

    A name is only weighted where it has a live price (``close`` non-NaN); a delisted/suspended
    name's event cell reads zero rather than a phantom position. The per-day L1 normalization means
    a day with no active event is flat (all-zero weights), never levered noise.
    """
    close = bundle["close"]
    membership = (
        bundle["membership"]
        .astype(float)
        .reindex(index=close.index, columns=close.columns)
        .ffill()
        .fillna(0.0)
        > 0.5
    )
    events = reconstitution_events(membership)
    adds = (events > 0.0).astype(float)
    dels = (events < 0.0).astype(float)

    signal = _active_window(adds, hold, 0).astype(float)  # long additions (flow window)
    if short_deletions:
        signal = signal - _active_window(dels, hold, 0).astype(float)
    if deletion_reversal:
        signal = signal + _active_window(dels, reversal_hold, reversal_lag).astype(float)

    signal = signal.where(close.notna(), 0.0)
    gross = signal.abs().sum(axis=1)
    weights = signal.div(gross.where(gross > 0.0), axis=0).fillna(0.0)
    return weights
