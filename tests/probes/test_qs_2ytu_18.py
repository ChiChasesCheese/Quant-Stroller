"""The whole-book engine sizes each name of a rebalance off a different NAV (qs-2ytu.18).

`quant.backtest.book_engine.BookNautilusEngine` replays a rebalance through
``_BookReplay.on_bar``, and Nautilus delivers the bars of one timestamp one instrument at a
time. Before the fix, every ``on_bar`` recomputed ``nav = cash + sum(pos x last_close)``. That
NAV marked names whose bar had not arrived yet at the PREVIOUS close, and it already included
the fees of the names sized earlier on the same bar. Each name of one rebalance was therefore
sized off a slightly different NAV. The close-fill twin ``share_ledger`` (the vectorised side of
the engine-agreement check) sizes the whole row off ONE NAV marked at that row's closes. On a
book of cheap names with a common market factor, the NAV error is a large part of a lot. Under
no order rule every flipped lot rounding becomes an order, and the next rebalance usually
reverses it.

Measured on fornax (podAA / qs-2ytu.10, #745): the cheap500 B0 control (500 names, CNY 3.6M,
2022-04..2026-07) sent 48,100 orders in Nautilus vs 43,051 in the twin (+11.7%). The CNY 5
per-order floor turned that into a 15.1 bps/yr engine gap, above the pre-registered 10 bps
tolerance, and failed podAA's P3.

**Claim**: on a 60-name correlated cheap-A-share book rebalanced every 5 sessions, the event
engine sends the same orders as the twin: order count within 2%, and at least 98% of the
(day, name) traded quantities identical.

**Fixed (qs-2ytu.18)**: ``_BookReplay`` now marks the book once per rebalance timestamp, at the
first bar of that timestamp and before any of its orders, at every name's close at that
timestamp (carried forward over missing bars). That is the twin's NAV. Red on main (order-count
gap 5.7%), now exact (0 differing trades). The ``xfail`` is removed, so this is a permanent
regression guard.

**Positive control**: the same comparator, given two twin ledgers that really disagree (the
same book sized off a NAV 1% apart), must report the disagreement. That shows a green claim
means "the engines agree", not "the comparator cannot see a difference".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.book_engine import BookNautilusEngine, ShareLedger, share_ledger

N_NAMES = 60
N_BARS = 120
EVERY = 5
CAPITAL = 7_200.0 * N_NAMES  # podAA's cheap500 per-name ticket (~CNY 7.2k, ~14 lots)
FEE_BPS, MIN_FEE, LIMIT = 5.0, 5.0, 0.10


def _book() -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DatetimeIndex]:
    """Cheap A-shares (CNY 3-10) on a 1.5%/day common factor plus 1.5%/day idio noise, EW."""
    rng = np.random.default_rng(1)
    idx = pd.date_range("2024-01-02", periods=N_BARS, freq="B", tz="UTC")
    mkt = rng.normal(0.0, 0.015, N_BARS)
    bars: dict[str, pd.DataFrame] = {}
    for k in range(N_NAMES):
        drift = np.cumsum(mkt + rng.normal(0.0, 0.015, N_BARS))
        px = np.round(rng.uniform(3.0, 10.0) * np.exp(drift), 2)
        bars[f"{600000 + k}.XSHG"] = pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e9}
        )
    w = pd.DataFrame(1.0 / N_NAMES, index=idx.tz_localize(None), columns=list(bars))
    return bars, w, pd.DatetimeIndex(w.index[::EVERY])


def _twin(
    bars: dict[str, pd.DataFrame], w: pd.DataFrame, sched: pd.DatetimeIndex, capital: float
) -> ShareLedger:
    close = pd.DataFrame(
        {
            c: pd.Series(b["close"].to_numpy(), index=pd.DatetimeIndex(b["ts"]).tz_localize(None))
            for c, b in bars.items()
        }
    )
    return share_ledger(
        w,
        close,
        starting_balance=capital,
        lot=100.0,
        commission_bps=FEE_BPS,
        min_fee=MIN_FEE,
        price_limit_pct=LIMIT,
        rebalance_on=sched,
    )


def _traded(fills: pd.DataFrame) -> pd.Series:
    """Net traded shares per (session, code)."""
    day = pd.DatetimeIndex(pd.to_datetime(fills["ts"]))
    day = (day.tz_localize(None) if day.tz is not None else day).normalize()
    return fills.assign(day=day).groupby(["day", "code"])["qty"].sum()


def _agreement(a: pd.DataFrame, b: pd.DataFrame) -> tuple[float, float]:
    """(relative order-count gap, share of (day, code) trades that are identical)."""
    n_a = a["order"].nunique() if len(a) else 0
    n_b = b["order"].nunique() if len(b) else 0
    both = pd.concat([_traded(a).rename("a"), _traded(b).rename("b")], axis=1).fillna(0.0)
    same = float((both["a"] == both["b"]).mean()) if len(both) else 1.0
    return abs(n_a - n_b) / max(n_b, 1), same


def test_event_engine_sends_the_twins_orders_on_a_correlated_cheap_book() -> None:
    bars, w, sched = _book()
    eng = BookNautilusEngine(starting_balance=CAPITAL, commission_bps=FEE_BPS).run(
        w, bars, market="cn.stock", rebalance_on=sched
    )
    gap, same = _agreement(eng.fills, _twin(bars, w, sched, CAPITAL).fills)
    assert gap <= 0.02, f"order-count gap {gap:.2%}"
    assert same >= 0.98, f"only {same:.1%} of (day, name) trades identical"


def test_comparator_flags_a_one_percent_nav_disagreement_positive_control() -> None:
    bars, w, sched = _book()
    base = _twin(bars, w, sched, CAPITAL).fills
    gap0, same0 = _agreement(base, base)
    assert gap0 == 0.0
    assert same0 == 1.0
    gap, same = _agreement(_twin(bars, w, sched, CAPITAL * 1.01).fills, base)
    assert not (gap <= 0.02 and same >= 0.98), (gap, same)
