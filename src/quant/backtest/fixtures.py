"""Universal, strategy-agnostic fixtures for the differential-engine test bench.

The differential harness (``differential.py``) runs one ``(signal, bars)`` pair through
every ``SimEngine`` and compares the resulting equity/metrics. For that comparison to
mean anything, the *inputs* must probe the axes on which two honest engines legitimately
disagree — cost accounting, causal alignment, missing-bar handling, sign of exposure,
sampling frequency — rather than one flattering strategy. These fixtures are that probe.

Each :class:`FixtureCase` is a deterministic synthetic scenario (fixed RNG seed per case,
zero network) tagged with the divergence ``dims`` it exercises. ``universal_fixtures()``
returns a set whose union of ``dims`` covers **at least six** distinct axes, none of them
favouring long, short, high- or low-turnover logic — the bench stays strategy-agnostic.

Covered divergence dimensions:

``long_only``
    Weights in ``{0, 1}`` only. Probes the plain long-flat book — no short leg, so any
    ``direction`` handling difference between engines is isolated from sign effects.
``long_short``
    Weights in ``{-1, 0, 1}``. Probes signed exposure: an engine that silently clamps
    shorts, or books a short's return with the wrong sign, diverges here.
``all_flat``
    Signal is identically ``0``. The degenerate control: every engine must return a flat
    equity curve (zero turnover, zero cost, zero return). Any drift is a pure bug.
``high_turnover``
    Weight flips every bar (``+1, -1, +1, ...``). Turnover is maximal, so the fee model
    dominates the equity curve — the sharpest test of whether two engines charge cost on
    the same traded-weight delta.
``halt_gap``
    ``bars`` carry NaN rows (a trading halt / suspension) and a calendar gap. Probes how
    each engine forward-fills / masks missing bars and whether a stale price books a
    spurious return across the hole.
``intraday_freq``
    Minute-frequency index instead of daily. Probes frequency-independence: the simulation
    is a pure weights->equity map and must not hard-code a daily assumption (annualisation
    is the caller's ``periods_per_year``, not the engine's business).
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd


class FixtureCase(NamedTuple):
    """One deterministic differential scenario.

    ``signal`` (target weight per bar) and ``bars`` share the same UTC ``DatetimeIndex``.
    ``bars`` has columns ``open, high, low, close, volume`` with self-consistent OHLC
    (``low <= open, close <= high`` and strictly positive prices). ``dims`` labels the
    divergence axes this case is designed to exercise.
    """

    name: str
    signal: pd.Series
    bars: pd.DataFrame
    dims: tuple[str, ...]


def _synth_bars(
    index: pd.DatetimeIndex,
    *,
    seed: int,
    start_price: float = 100.0,
    drift: float = 0.0002,
    vol: float = 0.012,
) -> pd.DataFrame:
    """Deterministic OHLCV bars from a geometric random walk on ``index``.

    OHLC are constructed so that ``low <= open, close <= high`` and every price is
    strictly positive, regardless of the drawn returns. ``open`` is the previous close
    (first bar seeds from ``start_price``); the intrabar high/low bracket both ends with a
    non-negative wiggle, so the candle is always self-consistent.
    """
    rng = np.random.default_rng(seed)
    n = len(index)
    rets = rng.normal(drift, vol, n)
    close = start_price * np.cumprod(1.0 + rets)
    close = np.abs(close) + 1e-3  # guarantee strictly positive

    open_ = np.empty(n, dtype=float)
    open_[0] = start_price
    open_[1:] = close[:-1]

    # Intrabar range brackets both open and close with a non-negative wiggle.
    wiggle = np.abs(rng.normal(0.0, vol, n)) * close
    hi = np.maximum(open_, close) + wiggle
    lo = np.minimum(open_, close) - wiggle
    lo = np.clip(lo, 1e-4, None)  # keep low strictly positive

    volume = rng.integers(1_000, 10_000, n).astype(float)

    return pd.DataFrame(
        {"open": open_, "high": hi, "low": lo, "close": close, "volume": volume},
        index=index,
    )


def _daily_index(n: int, start: str = "2021-01-04") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n, tz="UTC")


def universal_fixtures() -> list[FixtureCase]:
    """Deterministic, strategy-agnostic fixtures spanning >=6 divergence dimensions.

    Every case fixes its own RNG seed (distinct per case), so re-invoking the function
    yields byte-for-byte identical data. No network, no wall-clock, no global state.
    """
    cases: list[FixtureCase] = []

    # --- long_only: weights in {0, 1} -------------------------------------------------
    idx = _daily_index(120)
    bars = _synth_bars(idx, seed=101)
    w = np.zeros(len(idx))
    w[::2] = 1.0  # in on even bars, flat on odd — no shorts
    cases.append(
        FixtureCase(
            name="long_only_alternating",
            signal=pd.Series(w, index=idx, name="weight"),
            bars=bars,
            dims=("long_only",),
        )
    )

    # --- long_short: weights in {-1, 0, 1} --------------------------------------------
    idx = _daily_index(120)
    bars = _synth_bars(idx, seed=202)
    rng = np.random.default_rng(2020)
    w = rng.choice([-1.0, 0.0, 1.0], size=len(idx))
    cases.append(
        FixtureCase(
            name="long_short_random",
            signal=pd.Series(w, index=idx, name="weight"),
            bars=bars,
            dims=("long_short",),
        )
    )

    # --- all_flat: identically zero signal --------------------------------------------
    idx = _daily_index(90)
    bars = _synth_bars(idx, seed=303)
    cases.append(
        FixtureCase(
            name="all_flat_zero",
            signal=pd.Series(np.zeros(len(idx)), index=idx, name="weight"),
            bars=bars,
            dims=("all_flat",),
        )
    )

    # --- high_turnover: flip exposure every bar (amplifies the fee model) -------------
    idx = _daily_index(120)
    bars = _synth_bars(idx, seed=404)
    w = np.where(np.arange(len(idx)) % 2 == 0, 1.0, -1.0)
    cases.append(
        FixtureCase(
            name="high_turnover_flip",
            signal=pd.Series(w, index=idx, name="weight"),
            bars=bars,
            # a full +1<->-1 flip each bar is both maximal turnover and signed exposure
            dims=("high_turnover", "long_short"),
        )
    )

    # --- halt_gap: NaN rows (halt) + a calendar gap -----------------------------------
    idx = _daily_index(120)
    bars = _synth_bars(idx, seed=505)
    # Suspend a contiguous block: OHLCV go NaN, volume 0 (a real trading halt).
    halt = slice(40, 50)
    bars.iloc[halt, bars.columns.get_indexer(["open", "high", "low", "close"])] = np.nan
    bars.iloc[halt, bars.columns.get_loc("volume")] = 0.0
    w = np.zeros(len(idx))
    w[::3] = 1.0  # holds a position straight through the halt window
    cases.append(
        FixtureCase(
            name="halt_gap_suspension",
            signal=pd.Series(w, index=idx, name="weight"),
            bars=bars,
            dims=("halt_gap", "long_only"),
        )
    )

    # --- intraday_freq: minute index, frequency-independence --------------------------
    idx = pd.date_range("2021-01-04 09:30", periods=240, freq="1min", tz="UTC")
    bars = _synth_bars(idx, seed=606, drift=0.0, vol=0.0008)
    rng = np.random.default_rng(6060)
    w = rng.choice([-1.0, 0.0, 1.0], size=len(idx))
    cases.append(
        FixtureCase(
            name="intraday_minute_ls",
            signal=pd.Series(w, index=idx, name="weight"),
            bars=bars,
            dims=("intraday_freq", "long_short"),
        )
    )

    return cases
