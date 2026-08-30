"""CN commodity futures: exchange member-position flow + a roll-clean term structure (pod K).

Why this market at all: every A-share cross-sectional pod on this desk has died on the same
institutional wall -- **single names cannot be shorted**, so the short leg silently collapses and
the "long/short" headline is fiction. Chinese *commodity futures* have no such wall: both
directions are tradeable, T+0, commission is ~0.2-1 bp of notional with no stamp duty, and the
capacity of the liquid varieties is orders of magnitude above a <$0.5M book. This module carries
the two pieces of machinery that a futures cross-section needs and that the repo did not have.

**1. A roll-clean continuous price.** jqdata's ``<VAR>8888`` 主力连续 is a *splice*: on the day the
dominant contract changes it prints the price difference between two different contracts as if it
were a return. In contango the next contract is dearer, so the splice jumps up; in backwardation it
jumps down. A carry strategy is long backwardation and short contango, so those fabricated jumps
land systematically against it -- the previous ``cn_fut_carry`` rounds (ledger: Sharpe 0.99 / 1.15,
all REJECT on ``deflated_sharpe``) were measured on exactly that contaminated series.
:func:`continuous_series` rebuilds the series the honest way from single-contract files
(``cn_futures/daily/<CONTRACT>.parquet``): pick the dominant contract from open interest, take only
**within-contract** close-to-close returns, and compound them (ratio back-adjustment). The roll gap
disappears by construction; the roll *cost* comes back explicitly through :class:`RollAwareCost`.

**2. Member-position flow.** ``cn_futures/member_rank/`` is the exchanges' daily publication of the
top-20 seats by long open interest, short open interest and volume, per contract. That is a real
*position* series -- who is actually holding the risk -- not a sentiment proxy.
:func:`member_feature_panels` turns it into three (date x variety) panels: the net long tilt
(stock), its marginal change (flow), and the top-5 concentration. Publication happens after the
close of the same session, so every panel is lagged one bar here
(:data:`MEMBER_PUBLICATION_LAG`) *on top of* the backtest engine's own one-bar shift.

Everything in this module is a pure pandas transform: no I/O, no dataset paths, no network. The
fornax loaders live in ``research/pods/podK_futures_member/eval.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

__all__ = [
    "LONG_RANK",
    "MEMBER_PUBLICATION_LAG",
    "SHORT_RANK",
    "VOLUME_RANK",
    "ContinuousSeries",
    "RollAwareCost",
    "back_adjust",
    "continuous_series",
    "cs_thirds_ls",
    "dominant_contract",
    "hold_every",
    "member_feature_panels",
    "reduce_member_rows",
    "term_structure_carry",
    "tick_size_bps",
    "ts_momentum_weights",
]

# jqdata ``member_rank.rank_type`` values. 成交量 = volume, 持买单量 = long OI, 持卖单量 = short OI.
VOLUME_RANK = "成交量排名"
LONG_RANK = "持买单量排名"
SHORT_RANK = "持卖单量排名"

#: Member ranks for session ``t`` are published *after* ``t`` closes, so the earliest bar whose
#: entry price can embed them is ``t + 1``. The backtest engine already shifts weights one bar
#: (a weight formed on ``t`` earns the ``t -> t+1`` return, i.e. it is entered at ``t``'s close),
#: therefore the panels themselves must carry one extra bar of lag. Total data-to-fill lag: 2 bars.
MEMBER_PUBLICATION_LAG = 1

_DAYS_PER_MONTH = 30.436875


@dataclass(frozen=True)
class ContinuousSeries:
    """One variety's roll-clean continuous series, plus the bookkeeping the cost model needs.

    ``price`` is the ratio back-adjusted level (base 100) whose ``pct_change`` is exactly
    ``ret``; ``front`` is the *raw* dominant-contract close (the price a term-structure spread
    must be quoted against); ``roll`` marks the sessions on which the book actually had to
    close one contract and open another.
    """

    price: pd.Series
    ret: pd.Series
    front: pd.Series
    dominant: pd.Series
    roll: pd.Series
    carry: pd.Series
    n_rolls: int
    n_filled_gaps: int


# --------------------------------------------------------------------- dominant contract / roll --
def dominant_contract(
    open_interest: pd.DataFrame,
    expiry: pd.Series,
    *,
    switch_buffer: float = 0.10,
) -> pd.Series:
    """Which contract the book holds, decided from session ``t``'s open interest (causal).

    The dominant contract is the one carrying the most open interest, with two rules that stop
    the selection from manufacturing phantom rolls:

    * **never roll backwards** -- a candidate must expire no earlier than the incumbent, so the
      series always walks forward along the curve (and can therefore never oscillate);
    * **hysteresis** -- the challenger must beat the incumbent's open interest by
      ``switch_buffer`` (10% by default). Without it a 2% open-interest blip rolls the book
      early into a still-thin contract, and every premature roll is paid for twice: once in
      commission and spread, once in the worse fills a thin book gives you.

    A contract with no open interest on ``t`` is not a candidate; if the incumbent's open
    interest has gone to zero (it expired) the book must move, buffer or not. Returns a
    ``date -> contract code`` Series (``NaN`` before the variety lists / after it dies).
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
            incumbent_oi = row[held]
            if forward[challenger] <= 0.0:
                # nothing left on or beyond the incumbent's expiry -> restart on the fattest book
                held = int(row.argmax())
            elif incumbent_oi <= 0.0 or forward[challenger] > incumbent_oi * (1.0 + switch_buffer):
                held = challenger
        out.append(cols[held])
    return pd.Series(out, index=open_interest.index, dtype=object)


def back_adjust(
    close: pd.DataFrame, dominant: pd.Series, *, base: float = 100.0
) -> tuple[pd.Series, pd.Series, pd.Series, int]:
    """Ratio back-adjusted continuous price from **within-contract** returns only.

    The book holds ``dominant.shift(1)`` into session ``t`` (the contract chosen with ``t-1``'s
    information), so the return booked on ``t`` is that one contract's own close-to-close move.
    The price level is the compounding of those returns -- the roll never appears as a return,
    which is the whole point: a spliced series would print ``P_next / P_front - 1`` on roll days
    and hand a carry strategy a systematic fake P&L in both legs.

    Returns ``(price, ret, roll, n_filled_gaps)``. Inside the variety's live span a session with
    no usable within-contract return (a per-variety holiday or a one-day hole in the vendor file)
    is booked flat and counted in ``n_filled_gaps`` -- an honest receipt, not a silent fill.
    """
    idx = close.index
    if close.empty or not len(close.columns):
        empty = pd.Series(dtype=float, index=idx)
        return empty, empty, pd.Series(False, index=idx), 0
    contract_ret = close.pct_change(fill_method=None)
    col_ix = {c: i for i, c in enumerate(close.columns)}
    held = dominant.reindex(idx).shift(1)
    pos = np.array([col_ix.get(c, -1) if isinstance(c, str) else -1 for c in held], dtype=int)
    arr = contract_ret.to_numpy(dtype=float)
    rows = np.arange(len(idx))
    vals = np.where(pos >= 0, arr[rows, np.clip(pos, 0, None)], np.nan)
    ret = pd.Series(vals, index=idx)

    dom = dominant.reindex(idx)
    live = dom.notna()
    roll = (dom != dom.shift(1)) & live & live.shift(1, fill_value=False)
    # The live span starts at the first session that HAS a within-contract return: on the very
    # first day a contract is held there is no prior close to book a return against, and counting
    # that as a "filled gap" would put a phantom in every variety's receipt.
    usable = ret.notna()
    if not bool(live.any()) or not bool(usable.any()):
        empty = pd.Series(dtype=float, index=idx)
        return empty, empty, pd.Series(False, index=idx), 0
    lo = usable.idxmax()
    hi = live[::-1].idxmax()
    span = pd.Series((idx >= lo) & (idx <= hi), index=idx)
    n_filled = int((span & ret.isna()).sum())
    ret = ret.where(span)
    price = base * (1.0 + ret.fillna(0.0)).cumprod()
    return price.where(span), ret, roll.fillna(False), n_filled


def term_structure_carry(
    close: pd.DataFrame,
    open_interest: pd.DataFrame,
    expiry: pd.Series,
    dominant: pd.Series,
) -> pd.Series:
    """Annualized front-vs-next slope, positive = **backwardation** (front dearer than deferred).

    ``carry = (P_front / P_next - 1) * 12 / months_between``. ``next`` is the nearest contract
    expiring after the dominant one that actually trades on the day (open interest > 0 and a
    finite price). A positive value is the classic commodity-carry premium: the curve is
    backwardated, a long position rolls *down* the curve into a cheaper contract and earns the
    roll yield as the held contract converges to spot.

    Note the sign is the mirror of the old ``crossasset.cn_futures_panel`` ``carry`` field
    (``(index9999 - front8888) / front8888``, positive = contango): both say "go long
    backwardation", one just measures the slope the other way up.
    """
    idx = close.index
    if close.empty or not len(close.columns):
        return pd.Series(dtype=float, index=idx)
    cols = list(close.columns)
    exp = pd.to_datetime(expiry.reindex(cols), errors="coerce")
    exp_num = exp.to_numpy(dtype="datetime64[ns]").astype("float64")
    exp_num = np.where(np.isnan(exp_num), np.inf, exp_num)
    col_ix = {c: i for i, c in enumerate(cols)}
    px = close.to_numpy(dtype=float)
    oi = open_interest.reindex(index=idx, columns=cols).to_numpy(dtype=float)
    oi = np.where(np.isfinite(oi) & (oi > 0.0), oi, 0.0)

    out = np.full(len(idx), np.nan)
    dom = dominant.reindex(idx)
    for i in range(len(idx)):
        code = dom.iloc[i]
        j = col_ix.get(code, -1) if isinstance(code, str) else -1
        if j < 0:
            continue
        p_front = px[i, j]
        if not np.isfinite(p_front) or p_front <= 0.0:
            continue
        later = (exp_num > exp_num[j]) & (oi[i] > 0.0) & np.isfinite(px[i]) & (px[i] > 0.0)
        if not later.any():
            continue
        k = int(np.where(later, exp_num, np.inf).argmin())
        months = (exp_num[k] - exp_num[j]) / (_DAYS_PER_MONTH * 8.64e13)
        if not np.isfinite(months) or months <= 0.0:
            continue
        out[i] = (p_front / px[i, k] - 1.0) * (12.0 / months)
    return pd.Series(out, index=idx)


def continuous_series(
    close: pd.DataFrame,
    open_interest: pd.DataFrame,
    expiry: pd.Series,
    *,
    switch_buffer: float = 0.10,
) -> ContinuousSeries:
    """One variety's single-contract files -> a roll-clean continuous series + its carry."""
    oi = open_interest.reindex(index=close.index, columns=close.columns)
    oi = oi.where(close.notna() & (close > 0.0))
    dom = dominant_contract(oi, expiry, switch_buffer=switch_buffer)
    price, ret, roll, n_filled = back_adjust(close, dom)
    carry = term_structure_carry(close, oi, expiry, dom)
    col_ix = {c: i for i, c in enumerate(close.columns)}
    px = close.to_numpy(dtype=float)
    pos = np.array([col_ix.get(c, -1) if isinstance(c, str) else -1 for c in dom], dtype=int)
    rows = np.arange(len(close.index))
    front = pd.Series(
        np.where(pos >= 0, px[rows, np.clip(pos, 0, None)], np.nan), index=close.index
    )
    return ContinuousSeries(
        price=price,
        ret=ret,
        front=front.where(price.notna()),
        dominant=dom,
        roll=roll,
        carry=carry.where(price.notna()),
        n_rolls=int(roll.sum()),
        n_filled_gaps=n_filled,
    )


def tick_size_bps(front: pd.Series, *, lo: float = 0.2, hi: float = 25.0) -> float:
    """One tick as bps of price, estimated from the smallest non-zero daily price move.

    Prices live on an exchange tick grid, so over a few thousand sessions the *smallest*
    observed absolute close-to-close change is one tick (sub-tick moves are impossible).
    Rounding kills float-storage dust; the result is clipped into ``[lo, hi]`` bps so a single
    corrupt row cannot drive the cost model. This is the "1 tick of impact" the brief demands,
    measured per variety instead of guessed.
    """
    px = front.dropna()
    if len(px) < 30:
        return hi
    level = float(px.median())
    if not np.isfinite(level) or level <= 0.0:
        return hi
    d = np.abs(np.diff(px.to_numpy(dtype=float)))
    d = d[np.isfinite(d)]
    d = np.round(d, 8)
    d = d[d > level * 1e-7]
    if not len(d):
        return hi
    return float(np.clip(float(d.min()) / level * 1e4, lo, hi))


# ------------------------------------------------------------------------ member-position flow ---
def member_feature_panels(
    member: pd.DataFrame,
    *,
    index: pd.DatetimeIndex | None = None,
    lag: int = MEMBER_PUBLICATION_LAG,
) -> dict[str, pd.DataFrame]:
    """``member_rank`` long rows -> three (date x variety) panels, already publication-lagged.

    * ``net_tilt`` -- ``(top20 long OI - top20 short OI) / (long + short)`` in ``[-1, 1]``. The
      *stock*: how one-sided the reported seats are. Aggregated over every listed contract of the
      variety, because the flow can migrate down the curve without changing the variety's stance.
    * ``flow_change`` -- the same contrast built from ``indicator_increase`` (the exchange's own
      day-over-day delta) and normalised by the level. The *flow*: whose book grew today.
    * ``concentration`` -- top-5 seats as a share of the top-20, long and short pooled. High =
      the reported position sits in few hands.

    Every panel is shifted ``lag`` bars: the exchange publishes session ``t``'s ranks after
    ``t`` closes (see :data:`MEMBER_PUBLICATION_LAG`).
    """
    cols = {"day", "underlying_code", "rank_type", "indicator"}
    if member.empty or not cols.issubset(member.columns):
        empty = pd.DataFrame(index=index if index is not None else pd.DatetimeIndex([]))
        return {"net_tilt": empty, "flow_change": empty.copy(), "concentration": empty.copy()}

    m = member.loc[member["rank_type"].isin([LONG_RANK, SHORT_RANK])].copy()
    m["day"] = pd.to_datetime(m["day"], utc=True)
    m["variety"] = m["underlying_code"].astype(str).str.upper().str.strip()
    m["indicator"] = pd.to_numeric(m["indicator"], errors="coerce").fillna(0.0)
    if "indicator_increase" in m.columns:
        m["indicator_increase"] = pd.to_numeric(m["indicator_increase"], errors="coerce").fillna(
            0.0
        )
    else:
        m["indicator_increase"] = 0.0
    if "rank" in m.columns:
        m["rank"] = pd.to_numeric(m["rank"], errors="coerce")
    else:
        m["rank"] = np.nan

    def _side(frame: pd.DataFrame, value: str) -> pd.DataFrame:
        return frame.pivot_table(
            index="day", columns=["variety", "rank_type"], values=value, aggfunc="sum"
        )

    lvl = _side(m, "indicator")
    inc = _side(m, "indicator_increase")
    top5 = _side(m.loc[m["rank"] <= 5], "indicator")

    def _pair(panel: pd.DataFrame, rank_type: str) -> pd.DataFrame:
        if panel.empty:
            return pd.DataFrame(index=lvl.index)
        present = [c for c in panel.columns if c[1] == rank_type]
        out = panel[present]
        out.columns = pd.Index([c[0] for c in present], name="variety")
        return out

    long_lvl, short_lvl = _pair(lvl, LONG_RANK), _pair(lvl, SHORT_RANK)
    varieties = sorted(set(long_lvl.columns) | set(short_lvl.columns))
    days = lvl.index

    def _al(frame: pd.DataFrame) -> pd.DataFrame:
        return frame.reindex(index=days, columns=varieties).astype(float)

    ll, sl = _al(long_lvl), _al(short_lvl)
    li, si = _al(_pair(inc, LONG_RANK)), _al(_pair(inc, SHORT_RANK))
    l5, s5 = _al(_pair(top5, LONG_RANK)), _al(_pair(top5, SHORT_RANK))
    total = (ll + sl).where(lambda x: x > 0)

    panels = {
        "net_tilt": (ll - sl) / total,
        "flow_change": (li - si) / total,
        "concentration": (l5 + s5) / total,
    }
    out: dict[str, pd.DataFrame] = {}
    for name, panel in panels.items():
        p = panel.shift(lag)
        if index is not None:
            p = p.reindex(index=index, method="ffill")
        out[name] = p
    return out


# ------------------------------------------------------------------------ portfolio construction --
def reduce_member_rows(member: pd.DataFrame) -> pd.DataFrame:
    """Collapse ``member_rank`` to 2 rows per (day, variety, side). Exactly lossless for the panels.

    The raw archive is one row per (day, CONTRACT, side, seat) -- ~3.8M rows a year, ~40M over a
    2010-2026 sample, which does not want to sit in memory all at once. Every panel
    :func:`member_feature_panels` builds is a sum over (day, variety, side) of either *all* ranks
    or the *rank <= 5* subset, and summation is associative, so pre-summing into exactly those two
    buckets (emitted with sentinel ranks 1 and 20) reproduces ``net_tilt`` / ``flow_change`` /
    ``concentration`` element-for-element while cutting the row count by ~50x. Rows outside the
    two OI rank types (i.e. 成交量排名) are dropped: no panel reads them.
    """
    cols = {"day", "underlying_code", "rank_type", "indicator"}
    if member.empty or not cols.issubset(member.columns):
        return member
    d = member.loc[member["rank_type"].isin([LONG_RANK, SHORT_RANK])].copy()
    d["underlying_code"] = d["underlying_code"].astype(str).str.upper().str.strip()
    d["indicator"] = pd.to_numeric(d["indicator"], errors="coerce").fillna(0.0)
    d["indicator_increase"] = (
        pd.to_numeric(d["indicator_increase"], errors="coerce").fillna(0.0)
        if "indicator_increase" in d.columns
        else 0.0
    )
    rank = (
        pd.to_numeric(d["rank"], errors="coerce")
        if "rank" in d.columns
        else pd.Series(np.nan, index=d.index)
    )
    d["rank"] = np.where(rank.le(5).fillna(False).to_numpy(), 1, 20)
    return (
        d.groupby(["day", "underlying_code", "rank_type", "rank"], observed=True)[
            ["indicator", "indicator_increase"]
        ]
        .sum()
        .reset_index()
    )


def cs_thirds_ls(score: pd.DataFrame, *, frac: float = 1 / 3, min_names: int = 6) -> pd.DataFrame:
    """Cross-sectional tercile long/short: long the top ``frac``, short the bottom, gross = 1.

    Rows with fewer than ``min_names`` scored varieties are flat -- a "cross-section" of three
    names is a coin flip dressed as a portfolio, and the early years of any futures panel are
    exactly that.
    """
    if score.empty:
        return score.astype(float)
    valid = score.notna()
    n = valid.sum(axis=1)
    r = score.rank(axis=1, pct=True)
    w = (r > 1.0 - frac).astype(float) - (r <= frac).astype(float)
    w = w.where(valid, 0.0)
    w = w.where((n >= min_names), 0.0)
    gross = w.abs().sum(axis=1)
    return w.div(gross.where(gross > 0.0), axis=0).fillna(0.0)


def ts_momentum_weights(
    close: pd.DataFrame, *, lookback: int = 252, min_names: int = 6
) -> pd.DataFrame:
    """Time-series momentum control: sign of the trailing return, equal risk-free weight, gross 1."""
    mom = close.pct_change(lookback, fill_method=None)
    w = np.sign(mom).where(mom.notna(), 0.0)
    n = mom.notna().sum(axis=1)
    w = w.where(n >= min_names, 0.0)
    gross = w.abs().sum(axis=1)
    return w.div(gross.where(gross > 0.0), axis=0).fillna(0.0)


def hold_every(weights: pd.DataFrame, every: int) -> pd.DataFrame:
    """Refresh the book only every ``every``-th row, holding in between.

    Anchored at row 0 of the panel, which is a *prefix* of the full history in every walk-forward
    fold, so each fold sees the same rebalance calendar -- no timing-luck drift between folds.
    """
    if every <= 1 or weights.empty:
        return weights.fillna(0.0)
    return weights.iloc[::every].reindex(weights.index).ffill().fillna(0.0)


class RollAwareCost:
    """One-way trading cost **plus** the calendar roll the weight change cannot express.

    ``VectorEngine`` charges ``|Δw| x bps``. That is right for rebalancing and blind to rolling:
    on the day the dominant contract changes, the book closes one contract and opens another at
    full size even if the target weight did not move by a basis point. ``roll_share`` (a
    ``date x variety`` panel of ``roll_flag / n_live``) carries that event; summed across
    varieties it is the fraction of gross exposure that had to be re-established, which for a
    gross-1 tercile book is exactly the expected roll turnover.

    ``bps`` may be a scalar or a per-``(date, variety)`` panel (commission + one tick of impact,
    measured per variety); ``roll_bps`` is the *round-trip* charge for one roll (two legs).
    """

    def __init__(
        self,
        bps: float | pd.DataFrame,
        *,
        roll_bps: float = 0.0,
        roll_key: str = "roll_share",
    ) -> None:
        self.bps = bps
        self.roll_bps = float(roll_bps)
        self.roll_key = roll_key

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        if isinstance(self.bps, pd.DataFrame):
            fee = self.bps.reindex(index=weight_change.index, columns=weight_change.columns).ffill()
            base = (weight_change * fee.fillna(0.0) / 1e4).sum(axis=1)
        else:
            base = weight_change.sum(axis=1) * (float(self.bps) / 1e4)
        share = bars.get(self.roll_key)
        if share is None or self.roll_bps == 0.0:
            return base
        roll = share.reindex(index=weight_change.index, columns=weight_change.columns).fillna(
            0.0
        ).sum(axis=1) * (self.roll_bps / 1e4)
        return base + roll
