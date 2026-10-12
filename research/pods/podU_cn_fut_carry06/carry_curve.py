"""pod U — settle-based CN commodity futures curve, roll and limit-lock machinery (qs-2ytu.2).

Pure pandas/numpy transforms: no I/O, no dataset paths. ``eval.py`` feeds them the long frame
returned by :func:`quant.data.crossasset.cn_futures_contracts` (or a synthetic twin).

Timeline (pre-registered, README "Timing"): settlements of session ``d`` are published after
``d``; a decision taken with information through ``d-1`` trades at ``settle(d)`` (the exchange's
volume-weighted settlement price) and earns ``settle(d) -> settle(d+1)``. The backtest engine
shifts the signal panel by one bar, so every *information* panel here (carry, liquidity, the
roll decision) carries one extra bar of lag, while the *execution-day* panels (limit lock) are
stamped on ``d`` itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

__all__ = [
    "CarryBookCost",
    "LineageCurve",
    "apply_limit_locks",
    "build_lineage",
    "cs_thirds_ls",
    "dominant_contract",
    "hold_every",
    "sane_band_halfwidth",
]

SWITCH_BUFFER = 0.10  # OI hysteresis for the held contract (podK's rule, not swept)
MAX_ABS_LOG_SPREAD = 0.5  # |ln(near/far)| above this is a unit re-spec artefact, not a curve
BAND_CENTRE_TOL = 0.002  # stated band must be centred on pre_close within 0.2%
BAND_HW_RANGE = (0.01, 0.20)  # sane half-width of a CN commodity daily limit
DEFAULT_HALFWIDTH = 0.04  # last-resort band when neither the lineage nor its exchange has one
TICK_BPS_CLIP = (0.2, 50.0)


@dataclass(frozen=True)
class LineageCurve:
    """One lineage's curve-derived panels on its own trading calendar (UTC dates)."""

    price: pd.Series  # ratio back-adjusted settle price; returns are within one contract
    ret: pd.Series  # booked return on row t: settle(t)/settle(t-1)-1 of ``held[t]``
    held: pd.Series  # contract whose return row t books (= dominant decided on t-2)
    roll: pd.Series  # 1.0 on the first row that books a NEW contract
    carry: pd.Series  # daily carry reading from session d's settlements (info of d)
    money: pd.Series  # summed traded value across the lineage's contracts
    lock_up: pd.Series  # execution day d: the contract traded on d closes at its up limit
    lock_dn: pd.Series
    tick_bps: pd.Series  # one tick in bp of the held contract's settle
    n_rolls: int
    n_filled_gaps: int
    n_band_rebuilt: int
    n_band_rows: int
    n_carry_discarded: int


# ------------------------------------------------------------------------------ held contract ---
def dominant_contract(
    open_interest: pd.DataFrame, expiry: pd.Series, *, switch_buffer: float = SWITCH_BUFFER
) -> pd.Series:
    """Max-OI holdable contract, forward-only, with hysteresis (decided from session t's OI).

    ``open_interest`` must already be zero where a contract is not holdable; an incumbent whose
    OI drops to zero is rolled out regardless of the buffer (forced roll).
    """
    if open_interest.empty or not len(open_interest.columns):
        return pd.Series(dtype=object, index=open_interest.index)
    cols = list(open_interest.columns)
    exp = pd.to_datetime(expiry.reindex(cols), errors="coerce")
    exp_num = exp.to_numpy(dtype="datetime64[ns]").astype("float64")
    exp_num = np.where(np.isnan(exp_num), np.inf, exp_num)
    oi = open_interest.to_numpy(dtype=float)
    oi = np.where(np.isfinite(oi) & (oi > 0.0), oi, 0.0)
    held: int | None = None
    out: list[object] = []
    for i in range(oi.shape[0]):
        row = oi[i]
        if row.max() <= 0.0:
            held = None
            out.append(np.nan)
            continue
        if held is None:
            held = int(row.argmax())
        else:
            forward = np.where(exp_num >= exp_num[held], row, 0.0)
            challenger = int(forward.argmax())
            if forward[challenger] <= 0.0:
                held = int(row.argmax())
            elif row[held] <= 0.0 or forward[challenger] > row[held] * (1.0 + switch_buffer):
                held = challenger
        out.append(cols[held])
    return pd.Series(out, index=open_interest.index, dtype=object)


def _pick(panel: np.ndarray, codes: pd.Series, col_ix: dict[str, int]) -> np.ndarray:
    pos = np.array([col_ix.get(c, -1) if isinstance(c, str) else -1 for c in codes], dtype=int)
    rows = np.arange(panel.shape[0])
    return np.where(pos >= 0, panel[rows, np.clip(pos, 0, None)], np.nan)


# -------------------------------------------------------------------------------- limit bands ---
def sane_band_halfwidth(frame: pd.DataFrame) -> pd.Series:
    """Per-row stated limit half-width where the stated band is trustworthy, else NaN.

    Sane = centred on ``pre_close`` (the previous settle) within 0.2%, half-width in [1%, 20%],
    and the close inside it. Rejects ZCE ``1.07e9`` placeholders and SHFE off-centre bands.
    """
    pc = frame["pre_close"]
    hi, lo, cl = frame["high_limit"], frame["low_limit"], frame["close"]
    hw = (hi - pc) / pc
    mid = (hi + lo) / 2.0
    ok = (
        pc.gt(0)
        & ((mid / pc - 1.0).abs() <= BAND_CENTRE_TOL)
        & hw.between(*BAND_HW_RANGE)
        & (cl <= hi * (1 + 1e-9))
        & (cl >= lo * (1 - 1e-9))
    )
    return hw.where(ok)


def _tick_abs_by_year(close: pd.DataFrame, volume: pd.DataFrame) -> dict[int, float]:
    """Smallest recurring (>= 3x) positive close increment per year, within contracts."""
    px = close.where(volume > 0)
    d = px.diff().abs().round(6)
    out: dict[int, float] = {}
    years = d.index.year
    for y in np.unique(years):
        v = d.to_numpy()[years == y].ravel()
        v = v[np.isfinite(v) & (v > 0)]
        if not len(v):
            continue
        vals, counts = np.unique(v, return_counts=True)
        rec = vals[counts >= 3]
        out[int(y)] = float(rec.min() if len(rec) else vals.min())
    return out


# -------------------------------------------------------------------------------- one lineage ---
def build_lineage(
    rows: pd.DataFrame, *, exch_halfwidth: dict[int, float] | None = None
) -> LineageCurve:
    """Long contract rows of ONE lineage -> settle-based curve panels on its own calendar."""
    wide = {
        k: rows.pivot_table(index="date", columns="code", values=k, aggfunc="last")
        for k in (
            "settle",
            "close",
            "volume",
            "open_interest",
            "money",
            "pre_close",
            "high_limit",
            "low_limit",
        )
    }
    idx = wide["close"].index.sort_values()
    cols = sorted(wide["close"].columns)
    for k in wide:
        wide[k] = wide[k].reindex(index=idx, columns=cols)
    settle, close, vol, oi = wide["settle"], wide["close"], wide["volume"], wide["open_interest"]

    exp_raw = pd.to_datetime(rows.groupby("code")["expiry"].first().reindex(cols), errors="coerce")
    exp_idx = pd.DatetimeIndex(exp_raw)
    if exp_idx.tz is not None:
        exp_idx = exp_idx.tz_localize(None)
    exp = pd.Series(exp_idx, index=cols)
    missing = exp.isna()
    if missing.any():  # contract master missing -> 15th of the YYMM month in the code
        exp[missing] = [_expiry_from_code(c) for c in exp.index[missing]]
    exp_naive = pd.DatetimeIndex(exp)
    delivery_start = exp_naive.to_period("M").start_time.to_numpy(dtype="datetime64[ns]")

    live = (vol > 0) & (oi > 0) & (settle > 0)
    before_delivery = pd.DataFrame(
        idx.tz_localize(None).to_numpy()[:, None] < delivery_start[None, :], index=idx, columns=cols
    )
    holdable = live & before_delivery

    dom = dominant_contract(oi.where(holdable, 0.0), exp)
    held = dom.shift(2)  # decided on t-2's OI, traded at settle(t-1), books settle(t-1)->settle(t)
    col_ix = {c: i for i, c in enumerate(cols)}
    st = settle.to_numpy(dtype=float)
    s_now = _pick(st, held, col_ix)
    s_prev = _pick(np.vstack([np.full((1, st.shape[1]), np.nan), st[:-1]]), held, col_ix)
    ret = pd.Series(s_now / s_prev - 1.0, index=idx)
    roll = ((held != held.shift(1)) & held.notna() & held.shift(1).notna()).astype(float)

    usable = ret.notna()
    if usable.any():
        lo_t, hi_t = usable.idxmax(), held.notna()[::-1].idxmax()
        span = (idx >= lo_t) & (idx <= hi_t)
    else:
        span = np.zeros(len(idx), dtype=bool)
    span_s = pd.Series(span, index=idx)
    n_filled = int((span_s & ret.isna()).sum())
    ret = ret.where(span_s)
    price = (100.0 * (1.0 + ret.fillna(0.0)).cumprod()).where(span_s)

    # ---- carry: two largest-OI holdable live contracts, ordered by expiry ----
    oi_h = np.where(holdable.to_numpy(), oi.to_numpy(dtype=float), 0.0)
    oi_h = np.where(np.isfinite(oi_h), oi_h, 0.0)
    exp_days = pd.DatetimeIndex(exp_naive).to_numpy(dtype="datetime64[D]").astype("float64")
    carry = np.full(len(idx), np.nan)
    discarded = 0
    if oi_h.shape[1] >= 2:
        top2 = np.argpartition(-oi_h, 1, axis=1)[:, :2]
        for i in range(len(idx)):
            a, b = top2[i]
            if oi_h[i, a] <= 0 or oi_h[i, b] <= 0:
                continue
            near, far = (a, b) if exp_days[a] < exp_days[b] else (b, a)
            dt = exp_days[far] - exp_days[near]
            if not np.isfinite(dt) or dt <= 0:
                continue
            spread = np.log(st[i, near] / st[i, far])
            if not np.isfinite(spread):
                continue
            if abs(spread) > MAX_ABS_LOG_SPREAD:
                discarded += 1
                continue
            carry[i] = spread * 365.0 / dt

    # ---- limit lock on the execution day, for the contract traded that day ----
    traded = dom.shift(1)  # decided on d-1, traded at settle(d)
    hw_stated = pd.DataFrame(
        {c: sane_band_halfwidth(_contract_frame(wide, c)) for c in cols}, index=idx
    )
    hw_arr = hw_stated.to_numpy(dtype=float)
    years = np.asarray(idx.year)
    hw_by_year: dict[int, float] = {}
    for y in np.unique(years):
        v = hw_arr[years == y].ravel()
        v = v[np.isfinite(v)]
        if len(v):
            hw_by_year[int(y)] = float(np.median(v))
    fallback = np.array(
        [
            hw_by_year.get(int(y), (exch_halfwidth or {}).get(int(y), DEFAULT_HALFWIDTH))
            for y in years
        ]
    )
    pc = wide["pre_close"].to_numpy(dtype=float)
    rebuilt = ~np.isfinite(hw_arr)
    hw_use = np.where(rebuilt, fallback[:, None], hw_arr)
    up = np.where(rebuilt, pc * (1 + hw_use), wide["high_limit"].to_numpy(dtype=float))
    dn = np.where(rebuilt, pc * (1 - hw_use), wide["low_limit"].to_numpy(dtype=float))
    ticks = _tick_abs_by_year(close, vol)
    tick_row = np.array([ticks.get(int(y), np.nan) for y in years])
    cl = close.to_numpy(dtype=float)
    c_tr = _pick(cl, traded, col_ix)
    up_tr = _pick(up, traded, col_ix)
    dn_tr = _pick(dn, traded, col_ix)
    tol = np.where(np.isfinite(tick_row), tick_row, 1e-4 * np.abs(c_tr)) * 0.999
    lock_up = pd.Series(np.isfinite(c_tr) & (c_tr >= up_tr - tol), index=idx)
    lock_dn = pd.Series(np.isfinite(c_tr) & (c_tr <= dn_tr + tol), index=idx)
    have_row = np.isfinite(cl) & np.isfinite(pc)

    tick_bps = pd.Series(tick_row / s_now * 1e4, index=idx).clip(*TICK_BPS_CLIP)
    return LineageCurve(
        price=price,
        ret=ret,
        held=held,
        roll=roll.where(span_s, 0.0),
        carry=pd.Series(carry, index=idx),
        money=wide["money"].sum(axis=1, min_count=1),
        lock_up=lock_up,
        lock_dn=lock_dn,
        tick_bps=tick_bps,
        n_rolls=int(roll.where(span_s, 0.0).sum()),
        n_filled_gaps=n_filled,
        n_band_rebuilt=int((rebuilt & have_row).sum()),
        n_band_rows=int(have_row.sum()),
        n_carry_discarded=discarded,
    )


def _contract_frame(wide: dict[str, pd.DataFrame], code: str) -> pd.DataFrame:
    return pd.DataFrame(
        {k: wide[k][code] for k in ("pre_close", "high_limit", "low_limit", "close")}
    )


def _expiry_from_code(code: str) -> pd.Timestamp:
    digits = "".join(ch for ch in code.split(".")[0] if ch.isdigit())
    if len(digits) != 4:
        return pd.NaT
    yy, mm = int(digits[:2]), int(digits[2:])
    if not 1 <= mm <= 12:
        return pd.NaT
    return pd.Timestamp(year=2000 + yy, month=mm, day=15)


# --------------------------------------------------------------------------- book construction ---
def cs_thirds_ls(score: pd.DataFrame, *, frac: float = 1 / 3, min_names: int = 6) -> pd.DataFrame:
    """Tercile long/short, equal weight, gross 1; flat when fewer than ``min_names`` scored."""
    if score.empty:
        return score.astype(float)
    valid = score.notna()
    n = valid.sum(axis=1)
    r = score.rank(axis=1, pct=True)
    w = (r > 1.0 - frac).astype(float) - (r <= frac).astype(float)
    w = w.where(valid, 0.0).where(n >= min_names, 0.0)
    gross = w.abs().sum(axis=1)
    return w.div(gross.where(gross > 0.0), axis=0).fillna(0.0)


def hold_every(weights: pd.DataFrame, every: int) -> pd.DataFrame:
    """Refresh every ``every``-th row (anchored at row 0 -> the same calendar in every fold)."""
    if every <= 1 or weights.empty:
        return weights.fillna(0.0)
    return weights.iloc[::every].reindex(weights.index).ffill().fillna(0.0)


def apply_limit_locks(
    target: pd.DataFrame, lock_up: pd.DataFrame, lock_dn: pd.DataFrame
) -> tuple[pd.DataFrame, int]:
    """On an up-locked day a weight cannot rise; on a down-locked day it cannot fall.

    The blocked order carries to the next unlocked session (the target is re-applied every row).
    Returns the executable weights and the number of blocked (row, lineage) orders.
    """
    w_t = target.to_numpy(dtype=float)
    up = lock_up.reindex_like(target).fillna(False).to_numpy(dtype=bool)
    dn = lock_dn.reindex_like(target).fillna(False).to_numpy(dtype=bool)
    out = np.zeros_like(w_t)
    prev = np.zeros(w_t.shape[1])
    blocked_n = 0
    for i in range(w_t.shape[0]):
        w = w_t[i].copy()
        blocked = (up[i] & (w > prev + 1e-12)) | (dn[i] & (w < prev - 1e-12))
        blocked_n += int(blocked.sum())
        w[blocked] = prev[blocked]
        out[i] = w
        prev = w
    return pd.DataFrame(out, index=target.index, columns=target.columns), blocked_n


class CarryBookCost:
    """Per-leg commission + k ticks on ``|Δw|``, plus a two-leg roll on the held ``|w|``.

    ``VectorEngine`` only shows a cost model ``|Δw|``; a roll changes the contract without
    changing the weight, so the held book is re-derived from the same (causal) signal on the same
    bars the engine used -- ``signal_fn(bars).shift(1)`` is exactly the engine's ``w``.
    """

    def __init__(
        self,
        signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
        *,
        commission_bps: float,
        ticks: float,
    ) -> None:
        self.signal_fn = signal_fn
        self.commission_bps = float(commission_bps)
        self.ticks = float(ticks)

    def leg_bps(self, bars: dict[str, pd.DataFrame], like: pd.DataFrame) -> pd.DataFrame:
        tick = bars["tick_bps"].reindex(index=like.index, columns=like.columns)
        return self.commission_bps + self.ticks * tick.fillna(TICK_BPS_CLIP[1])

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        fee = self.leg_bps(bars, weight_change)
        trade = (weight_change * fee).sum(axis=1) / 1e4
        held = (
            self.signal_fn(bars)
            .shift(1)
            .reindex(index=weight_change.index, columns=weight_change.columns)
            .fillna(0.0)
        )
        roll = bars["roll"].reindex(index=weight_change.index, columns=weight_change.columns)
        roll_cost = (held.abs() * roll.fillna(0.0) * 2.0 * fee).sum(axis=1) / 1e4
        return trade + roll_cost
