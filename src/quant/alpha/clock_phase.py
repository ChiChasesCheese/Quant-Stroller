"""Crypto clock-phase alpha — round-mark (hour / 5m / 15m) return predictability.

Mechanism (six-perp Binance-style evidence): algorithmic trading, inventory
cycles, and funding-adjacent flows create *periodic* return / volatility
spikes at round wall-clock marks (top of hour, every 5 minutes, every 15
minutes). The tradeable claim here is that **bar timestamps alone** carry a
predictable phase feature for the *next* bar's return.

This is a different mechanism from the rejected ``intraday_reversal_*`` family
(which bets mean-reversion of the open→mark return into the rest of the
session). Family name: ``crypto_clock_phase``. Tick-level trade regularity is
out of scope until tick data lands; this module only covers the bar-return
leg of the scout ticket (qs-9hf).

All helpers are strictly causal: they read only the bar's own timestamp (and
optional OHLC for Factor ABC wiring), never future prices.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from quant.alpha.base import Factor

FAMILY = "crypto_clock_phase"
Grain = Literal["hour", "5m", "15m"]

_N_BUCKETS: dict[Grain, int] = {"hour": 24, "5m": 12, "15m": 4}


def _as_utc_index(ts: pd.DatetimeIndex | pd.Series | pd.Index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(ts)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return idx


def clock_bucket(
    ts: pd.DatetimeIndex | pd.Series | pd.Index, *, grain: Grain = "hour"
) -> pd.Series:
    """Map each timestamp to its clock-phase bucket id (non-negative int).

    - ``hour``: UTC hour-of-day ``[0, 23]``
    - ``5m``: minute-of-hour // 5 → ``[0, 11]``
    - ``15m``: minute-of-hour // 15 → ``[0, 3]``

    Uses wall-clock fields of ``ts`` only — no prices, no lookahead.
    """
    if grain not in _N_BUCKETS:
        raise ValueError(f"grain must be one of {sorted(_N_BUCKETS)}, got {grain!r}")
    idx = _as_utc_index(ts)
    if grain == "hour":
        values = idx.hour.astype(np.int64)
    elif grain == "5m":
        values = (idx.minute // 5).astype(np.int64)
    else:
        values = (idx.minute // 15).astype(np.int64)
    return pd.Series(values, index=idx, name=f"clock_{grain}")


def phase_dummies(
    ts: pd.DatetimeIndex | pd.Series | pd.Index, *, grain: Grain = "hour"
) -> pd.DataFrame:
    """One-hot encoding of :func:`clock_bucket` over the full bucket alphabet."""
    buckets = clock_bucket(ts, grain=grain)
    n = _N_BUCKETS[grain]
    out = pd.DataFrame(0.0, index=buckets.index, columns=range(n), dtype=np.float64)
    for b in range(n):
        out.loc[buckets == b, b] = 1.0
    return out


def _on_round_mark(idx: pd.DatetimeIndex, *, grain: Grain) -> np.ndarray:
    """Boolean mask: bar sits on a round mark for ``grain``."""
    if grain == "hour":
        mask = (idx.minute == 0) & (idx.second == 0)
    elif grain == "5m":
        mask = (idx.minute % 5 == 0) & (idx.second == 0)
    else:
        mask = (idx.minute % 15 == 0) & (idx.second == 0)
    return np.asarray(mask, dtype=bool)


def clock_phase_signal(
    bars: pd.DataFrame,
    *,
    grain: Grain = "hour",
    long_on_mark: bool = True,
) -> pd.Series:
    """Position in ``{+1, 0}`` (or ``{-1, 0}`` if ``long_on_mark=False``) from clock only.

    ``+1`` on round marks for ``grain`` when ``long_on_mark`` else ``-1``; flat
    elsewhere. Reads ``bars['ts']`` if present, else the frame index.
    """
    if grain not in _N_BUCKETS:
        raise ValueError(f"grain must be one of {sorted(_N_BUCKETS)}, got {grain!r}")
    raw_ts = bars["ts"] if "ts" in bars.columns else bars.index
    idx = _as_utc_index(raw_ts)
    mark = _on_round_mark(idx, grain=grain)
    level = 1.0 if long_on_mark else -1.0
    values = np.where(mark, level, 0.0)
    # Align to bars.index (may differ from ts column if caller passed both).
    return pd.Series(values, index=bars.index, dtype=np.float64, name=f"{FAMILY}_{grain}")


def clock_phase_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    grain: Grain = "hour",
    long_on_mark: bool = True,
) -> pd.DataFrame:
    """(date x asset) weights from the close panel's DatetimeIndex.

    Unit gross on round-mark rows (equal-weight across columns); flat otherwise.
    Strictly causal — only the row timestamp is used.
    """
    close = bundle["close"]
    if close.empty:
        return close.astype(float)
    idx = _as_utc_index(close.index)
    mark = _on_round_mark(idx, grain=grain)
    level = 1.0 if long_on_mark else -1.0
    n_assets = close.shape[1]
    if n_assets == 0:
        return close.astype(float)
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=np.float64)
    if mark.any():
        per = level / float(n_assets)
        w.loc[mark] = per
    # Zero where price is missing (cannot trade).
    w = w.where(close.notna(), 0.0)
    return w


def meets_cost_wall(expected_gross_bps: float, *, one_way_spread_bps: float) -> bool:
    """Single-trade cost wall: expected gross edge must be >= 2x one-way spread.

    Intraday clock-phase edges are tiny; if the planted / estimated gross move
    cannot clear twice the one-way cost, the trade is not economically liveable
    under this propshop's ``cost_profile`` (never relax fees for small capital).
    """
    if expected_gross_bps < 0 or one_way_spread_bps < 0:
        raise ValueError("bps inputs must be non-negative")
    return float(expected_gross_bps) >= 2.0 * float(one_way_spread_bps)


class ClockPhase(Factor):
    """Factor ABC wrapper around :func:`clock_phase_signal`.

    Name is always prefixed with the family ``crypto_clock_phase`` so ledger /
    scoreboard rows cannot collide with rejected ``intraday_reversal_*``.
    """

    def __init__(self, *, grain: Grain = "hour", long_on_mark: bool = True) -> None:
        if grain not in _N_BUCKETS:
            raise ValueError(f"grain must be one of {sorted(_N_BUCKETS)}, got {grain!r}")
        self.grain: Grain = grain
        self.long_on_mark = bool(long_on_mark)
        self.name = f"{FAMILY}_{grain}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return clock_phase_signal(bars, grain=self.grain, long_on_mark=self.long_on_mark)
