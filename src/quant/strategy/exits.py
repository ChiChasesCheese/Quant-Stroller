"""Declarative exit management — freqtrade's minimal_roi / stoploss / trailing / signal.

A freqtrade strategy's behavior lives as much in *how it exits* as in its entry
signal: a `minimal_roi` time-decaying take-profit table, a fixed `stoploss`, an
optional `trailing_stop`, and the exit signal. Our `Strategy` only emitted
entry/exit *events*; this module turns (entries, exits, bars, policy) into actual
**trades** by simulating each position's exit — the missing piece for porting
freqtrade strategies faithfully.

Pure and engine-agnostic: no indicators, no market structure, no I/O. Strictly
causal — the simulation walks bars left to right and a trade's exit depends only
on bars up to and including the exit bar.

Fill conventions (documented, freqtrade-like):
- **Entry** fills at the *next* bar's open after the entry signal.
- Each held bar (from the entry bar onward) is checked in priority order, and the
  **first** trigger closes the trade:
  1. **stoploss** — if the bar's low pierces ``entry·(1+stoploss)``, fill at that
     stop level (checked first → conservative on an ambiguous bar).
  2. **roi** — if the bar's high reaches ``entry·(1+roi(elapsed))`` for the ROI
     applicable to the minutes held, fill at that target.
  3. **trailing** — once peak profit ≥ ``trailing_stop_positive_offset``, trail
     ``trailing_stop_positive`` below the peak high; fill at the trail level.
  4. **signal** — if the exit signal is set, fill at the bar's close.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

_TRADE_COLS = ["entry_ts", "exit_ts", "entry_price", "exit_price", "bars_held", "ret", "reason"]


@dataclass(frozen=True)
class ExitPolicy:
    """Freqtrade-style exit rules. ``minimal_roi`` maps minutes-held → the minimum
    fractional profit at which to take it (the applicable entry is the largest key
    ≤ elapsed minutes). ``stoploss`` is a negative fraction."""

    minimal_roi: dict[int, float] = field(default_factory=lambda: {0: 9.99})
    stoploss: float = -1.0
    trailing_stop: bool = False
    trailing_stop_positive: float = 0.0
    trailing_stop_positive_offset: float = 0.0
    use_exit_signal: bool = True


def _roi_for(policy: ExitPolicy, elapsed_min: float) -> float:
    applicable = [thr for mins, thr in policy.minimal_roi.items() if mins <= elapsed_min]
    return min(applicable) if applicable else max(policy.minimal_roi.values())


def simulate_exits(
    entries: pd.Series,
    exits: pd.Series,
    bars: pd.DataFrame,
    policy: ExitPolicy,
    *,
    bar_minutes: int | None = None,
) -> pd.DataFrame:
    """Simulate trades from entry/exit signals + bars under ``policy``.

    Returns a trades frame with columns :data:`_TRADE_COLS`, one row per closed
    (or end-of-data) trade. ``bar_minutes`` defaults to the median bar spacing."""
    df = bars.set_index("ts") if "ts" in bars.columns else bars
    idx = df.index
    if bar_minutes is None:
        bar_minutes = max(1, int(idx.to_series().diff().median().total_seconds() // 60))
    o = df["open"].to_numpy(dtype=float)
    h = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)
    ent = entries.reindex(idx).fillna(False).to_numpy(dtype=bool)
    ex = exits.reindex(idx).fillna(False).to_numpy(dtype=bool)
    n = len(idx)

    trades: list[dict[str, object]] = []
    i = 0
    while i < n - 1:
        if not ent[i]:
            i += 1
            continue
        # entry fills at the next bar's open
        e = i + 1
        entry_price = o[e]
        peak = h[e]
        exit_idx = exit_price = reason = None
        j = e
        while j < n:
            peak = max(peak, h[j])
            elapsed = (j - e) * bar_minutes
            stop_level = entry_price * (1.0 + policy.stoploss)
            roi_level = entry_price * (1.0 + _roi_for(policy, elapsed))
            if low[j] <= stop_level and policy.stoploss > -1.0:
                exit_idx, exit_price, reason = j, stop_level, "stoploss"
                break
            if h[j] >= roi_level:
                exit_idx, exit_price, reason = j, roi_level, "roi"
                break
            if policy.trailing_stop and peak >= entry_price * (
                1.0 + policy.trailing_stop_positive_offset
            ):
                trail = peak * (1.0 - policy.trailing_stop_positive)
                if low[j] <= trail:
                    exit_idx, exit_price, reason = j, trail, "trailing"
                    break
            if policy.use_exit_signal and ex[j]:
                exit_idx, exit_price, reason = j, c[j], "signal"
                break
            j += 1
        if exit_idx is None:  # ran off the end — close at the last bar's close
            exit_idx, exit_price, reason = n - 1, c[n - 1], "eod"
        trades.append(
            {
                "entry_ts": idx[e],
                "exit_ts": idx[exit_idx],
                "entry_price": entry_price,
                "exit_price": exit_price,
                "bars_held": exit_idx - e,
                "ret": exit_price / entry_price - 1.0,
                "reason": reason,
            }
        )
        i = exit_idx + 1  # one trade at a time: resume after the exit

    return pd.DataFrame(trades, columns=_TRADE_COLS)
