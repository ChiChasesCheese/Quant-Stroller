"""qs-a1kv: Martin Luk swing system with MINUTE-level entries (Alpaca SIP, 2016 →).

The hourly retest (``martin_luk_hourly_e2e.py``) could not decide anything: whether the dip
inside the hourly trigger bar came before or after the fill swung the book from Sharpe -2.0 to
+0.67. Minute bars (``us.intraday_1m_alpaca``, survivorship-free, read via
``quant.data.alpaca_bars``) resolve that ordering and let the entry follow the transcript's
chart cadence literally: "开盘头五分钟用一分钟图, 过了五分钟不到一个小时用五分钟图, 一个小时以后
用 15 分钟图" — buy the moment price exceeds the previous bar's high on the chart in force.

Predeclared (written before any minute bar was read)
----------------------------------------------------
* daily context at the PRIOR close and the EP gap screen: identical to the hourly script
  (qs-3sbv definitions; ADR/$vol/price eligibility, EMA9>21>50 rising, +30% off the 63d low,
  not extended; EP = open gap >= 10% and the first 30 minutes trade >= 0.5x the 50d average
  daily volume).
* chart in force at minute m (0 = 09:30): 1-min for m < 5, 5-min for 5 <= m < 60, 15-min after;
  trigger when the minute's high exceeds the previous COMPLETED bar's high on that chart; fill
  at max(minute open, that high). No trigger on minute 0 (no prior 1-min bar in session).
* pullback is armed by a touch of the prior-close EMA9 — in the last 3 sessions, or by today's
  low in a minute strictly before the trigger minute; EP is armed from minute 30 on (its first-30-minute volume
  screen must be complete before any EP fill — no look-ahead).
* stop = the day's low in the minutes BEFORE the fill minute ("当天最低点" as known at the fill);
  if the fill minute's own low is lower, ``cons`` assumes it printed after the fill (stopped in
  that minute), ``opt`` that it came first (stop includes it). On minute bars this bracket is
  expected to be narrow; ``cons`` decides.
* width <= min(ADR/2, cap) and >= 0.5%; entry window = before 15:30 (``first_hour``: m < 60).
* stops on the entry day are checked minute by minute; on later days the stop is fixed during
  the session, so the daily open/low decide it exactly (gap → open, else the stop).
* sizing / breakeven / 9EMA trail / partials / QQQ regime / 20 bps per side: as qs-3sbv.

Walk-forward: the same 16-config grid as the hourly run ({all day | first hour} x {regime
on/off} x {trail EMA9/21} x {cap 5%/3%}), picked on IS 2016-01-04..2021-06-30, judged on OOS
2021-07-01..2026-07-02. All grid configs + baseline + ``opt`` bracket are charged to family
``martin_luk_swing``.

Usage (fornax, where the archive lives)::

    PYTHONPATH=src python research/martin_luk_minute_e2e.py run --no-ledger
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import martin_luk_swing_e2e as daily

OUT = Path(__file__).resolve().parent / "martin_luk_minute_results.json"
CACHE = Path(__file__).resolve().parents[1] / ".baseline_cache" / "qs-a1kv"
FAMILY = "martin_luk_swing"
M_START = "2016-01-04"
IS_END = "2021-06-30"
OOS_START = "2021-07-01"
D_END = "2026-07-02"
N_MIN = 390


@dataclass(frozen=True)
class MParams:
    risk: float = 0.005
    max_w: float = 0.25
    gross: float = 1.0
    min_dv: float = 50e6
    min_px: float = 3.0
    min_adr: float = 0.05
    stop_cap: float = 0.05
    market_filter: bool = True
    first_hour: bool = False
    trail_span: int = 9
    bracket: str = "cons"
    fee_bps: float = 20.0
    fallback_daily: bool = False  # robustness: candidates without minutes use qs-3sbv close entry


# --------------------------------------------------------------------------- data


@dataclass
class Ctx:
    days: pd.DatetimeIndex
    codes: list[str]
    dc: np.ndarray
    do: np.ndarray
    dl: np.ndarray
    dh: np.ndarray
    dvol: np.ndarray
    ddv: np.ndarray
    ctx: np.ndarray
    ep_gap: np.ndarray
    touch3: np.ndarray
    e9prev: np.ndarray
    adrprev: np.ndarray
    v50prev: np.ndarray
    score: np.ndarray
    mkt: np.ndarray
    ema: dict[int, np.ndarray]
    scale: np.ndarray  # adjusted / raw daily close, to put raw minute prints on the panel basis
    minutes: dict[tuple[int, int], np.ndarray]  # (day, name) -> (390, 4) o/h/l/v, adjusted
    qa_drop: list[tuple[str, str, float, float]]


def load(p: MParams) -> Ctx:
    from quant.data.alpaca_bars import alpaca_minute_bars, archived_requests

    b = daily.load_bundle()
    c, o, h, lo, v = (b[k] for k in ("close", "open", "high", "low", "volume"))
    e9, e21, e50 = (daily._ema(c, s) for s in (9, 21, 50))
    adr = (h / lo - 1.0).rolling(20, min_periods=15).mean()
    dv20 = b["dollar_volume"].rolling(20, min_periods=15).median()
    elig = (dv20 >= p.min_dv) & (c >= p.min_px) & (adr >= p.min_adr)
    trend = (e9 > e21) & (e21 > e50) & (e21 > e21.shift(5))
    run = c >= 1.30 * lo.rolling(63, min_periods=40).min()
    not_ext = c <= e9 * (1.0 + adr)
    touch3 = (lo <= e9).astype(float).rolling(3, min_periods=1).max() > 0
    q = b["qqq"].iloc[:, 0]
    q9, q21 = q.ewm(span=9, adjust=False).mean(), q.ewm(span=21, adjust=False).mean()
    mkt = (q > q21) & (q9 > q21)
    raw_close = b["dollar_volume"] / v.replace(0.0, np.nan)
    scale = (c / raw_close).ffill()

    days_all = c.index
    days = days_all[(days_all >= M_START) & (days_all <= D_END)]
    sel = days_all.get_indexer(days)

    def arr(x: pd.DataFrame) -> np.ndarray:
        return x.to_numpy()[sel]

    codes = list(c.columns)
    col = {k: i for i, k in enumerate(codes)}
    sc = arr(scale)
    dh, dl = arr(h), arr(lo)
    qa_drop: list[tuple[str, str, float, float]] = []
    minutes: dict[tuple[int, int], np.ndarray] = {}
    day_ix = {d.date(): i for i, d in enumerate(days)}
    for day in sorted(archived_requests()):
        d = day_ix.get(day)
        if d is None:
            continue
        df = alpaca_minute_bars(day)
        if df.empty:
            continue
        open_utc = pd.Timestamp(f"{day} 09:30", tz="America/New_York").tz_convert("UTC")
        m = ((df["ts"] - open_utc).dt.total_seconds() // 60).astype(int)
        df = df.assign(m=m)[(m >= 0) & (m < N_MIN)]
        for code, g in df.groupby("code"):
            j = col.get(str(code))
            if j is None or not np.isfinite(sc[d, j]):
                continue
            a = np.full((N_MIN, 4), np.nan)
            idx = g["m"].to_numpy()
            k = sc[d, j]
            a[idx, 0] = g["open"].to_numpy() * k
            a[idx, 1] = g["high"].to_numpy() * k
            a[idx, 2] = g["low"].to_numpy() * k
            a[idx, 3] = g["volume"].to_numpy()
            # QA: the session's minute extremes must match the daily bar (both adjusted); a miss
            # means a wrong-entity ticker mapping or a bad print — drop the symbol-day.
            dh_, dl_ = dh[d, j], dl[d, j]
            mh, ml = np.nanmax(a[:, 1]), np.nanmin(a[:, 2])
            if not (abs(mh / dh_ - 1) <= 0.01 and abs(ml / dl_ - 1) <= 0.01):
                qa_drop.append((str(days[d].date()), str(code), float(mh / dh_), float(ml / dl_)))
                continue
            minutes[(d, j)] = a
    return Ctx(
        days=days,
        codes=codes,
        dc=arr(c),
        do=arr(o),
        dl=arr(lo),
        dh=arr(h),
        dvol=arr(v),
        ddv=arr(b["dollar_volume"]),
        ctx=arr((elig & trend & run & not_ext).shift(1).fillna(False)),
        ep_gap=arr(elig.shift(1).fillna(False) & (o >= 1.10 * c.shift(1))),
        touch3=arr(touch3.shift(1).fillna(False)),
        e9prev=arr(e9.shift(1)),
        adrprev=arr(adr.shift(1)),
        v50prev=arr(v.rolling(50, min_periods=30).mean().shift(1)),
        score=arr((c / c.shift(63) - 1.0).shift(1)),
        mkt=mkt.shift(1).reindex(days).fillna(False).to_numpy(dtype=bool),
        ema={s: arr(daily._ema(c, s)) for s in (9, 21)},
        scale=sc,
        minutes=minutes,
        qa_drop=qa_drop,
    )


# --------------------------------------------------------------------------- trigger


def _prev_bar_high(hi: np.ndarray, m: int) -> float:
    """High of the previous completed bar on the chart in force at minute m."""
    if m < 5:
        return float(hi[m - 1]) if m >= 1 else np.nan
    width = 5 if m < 60 else 15
    b = m // width
    seg = hi[(b - 1) * width : b * width]
    return float(np.nanmax(seg)) if np.isfinite(seg).any() else np.nan


def first_trigger(cx: Ctx, d: int, j: int, p: MParams, ep: bool) -> tuple[int, float, float] | None:
    a = cx.minutes.get((d, j))
    if a is None:
        return None
    o, hi, lo = a[:, 0], a[:, 1], a[:, 2]
    e9, adr = cx.e9prev[d, j], cx.adrprev[d, j]
    if not np.isfinite(e9) or not np.isfinite(adr):
        return None
    if ep:
        first30 = np.nansum(a[:30, 3])
        if not first30 >= 0.5 * cx.v50prev[d, j]:
            return None
    cap = min(0.5 * adr, p.stop_cap)
    touched = bool(cx.touch3[d, j])
    low_before = np.inf
    last = 60 if p.first_hour else N_MIN - 30
    for m in range(1, last):
        if m >= 1 and np.isfinite(lo[m - 1]):
            low_before = min(low_before, lo[m - 1])
            if not ep and lo[m - 1] <= e9:
                touched = True
        if not np.isfinite(hi[m]):
            continue
        armed = (m >= 30) if ep else touched  # EP: its volume screen needs minutes 0-29 first
        if not armed:
            continue
        ph = _prev_bar_high(hi, m)
        if not np.isfinite(ph) or hi[m] <= ph:
            continue
        fill = max(float(o[m]), ph) if np.isfinite(o[m]) else ph
        if fill > e9 * (1 + adr) * 1.5:
            continue
        stop = min(low_before, float(lo[m])) if p.bracket == "opt" else low_before
        if not np.isfinite(stop) or stop <= 0:
            continue
        width = fill / stop - 1.0
        if 0.005 <= width <= cap:
            return m, fill, stop
    return None


# --------------------------------------------------------------------------- book


@dataclass
class _Pos:
    j: int
    d0: int
    setup: str
    entry: float
    stop: float
    stop0: float
    shares: float
    shares0: float
    last: float
    partials: int = 0
    be: bool = False
    proceeds: float = 0.0


def simulate(cx: Ctx, p: MParams) -> dict[str, Any]:
    n_days = cx.dc.shape[0]
    fee = p.fee_bps / 1e4
    trail, e9d = cx.ema[p.trail_span], cx.ema[9]
    equity = np.ones(n_days)
    cash = 1.0
    book: dict[int, _Pos] = {}
    trades: list[dict[str, Any]] = []
    streak = pause = 0
    stats = {"cand": 0, "cand_no_minutes": 0}

    def close_out(pos: _Pos, px: float, d: int, why: str) -> None:
        nonlocal cash, streak, pause
        cash += pos.shares * px * (1 - fee)
        avg_exit = (pos.proceeds + pos.shares * px) / pos.shares0
        r_mult = (avg_exit - pos.entry) / (pos.entry - pos.stop0)
        trades.append(
            {
                "code": cx.codes[pos.j],
                "setup": pos.setup,
                "entry_date": str(cx.days[pos.d0].date()),
                "exit_date": str(cx.days[d].date()),
                "days": d - pos.d0,
                "entry": pos.entry,
                "stop_pct": pos.entry / pos.stop0 - 1.0,
                "ret": avg_exit / pos.entry - 1.0,
                "R": r_mult,
                "why": why,
            }
        )
        streak = streak + 1 if r_mult < 0 else 0
        if streak >= 5:
            pause = 2
        del book[pos.j]

    for d in range(1, n_days):
        for j in list(book):  # carried positions: fixed stop all session → daily O/L is exact
            pos = book[j]
            o, lo = cx.do[d, j], cx.dl[d, j]
            if np.isfinite(o) and o <= pos.stop:
                close_out(pos, float(o), d, "stop_gap")
            elif np.isfinite(lo) and lo <= pos.stop:
                close_out(pos, pos.stop, d, "stop")
        eq_prev = equity[d - 1]
        if pause > 0:
            pause -= 1
        elif (cx.mkt[d] or not p.market_filter) and eq_prev > 0:
            cands = np.flatnonzero(cx.ctx[d] | cx.ep_gap[d])
            fills = []
            daily_fb: list[int] = []
            for j in cands:
                if j in book:
                    continue
                stats["cand"] += 1
                if (d, j) not in cx.minutes:
                    stats["cand_no_minutes"] += 1
                    if p.fallback_daily:
                        daily_fb.append(j)
                    continue
                trig = first_trigger(cx, d, j, p, ep=bool(cx.ep_gap[d, j]) and not cx.ctx[d, j])
                if trig is not None:
                    sc = cx.score[d, j]
                    fills.append((trig[0], -(sc if np.isfinite(sc) else -9.0), j, trig))
            fills.sort()
            used = sum(q.shares * q.last for q in book.values()) / eq_prev
            risk = p.risk * (0.5 if streak >= 3 else 1.0)
            for _, _, j, (m, fill, stop) in fills:
                w = min(risk / (fill / stop - 1.0), p.max_w, p.gross - used)
                if w < 0.02:
                    break
                sh = w * eq_prev / fill
                cash -= sh * fill * (1 + fee)
                used += w
                pos = _Pos(
                    j=j,
                    d0=d,
                    setup="pb" if cx.ctx[d, j] else "ep",
                    entry=fill,
                    stop=stop,
                    stop0=stop,
                    shares=sh,
                    shares0=sh,
                    last=fill,
                )
                book[j] = pos
                a = cx.minutes[(d, j)]
                if p.bracket == "cons" and np.isfinite(a[m, 2]) and a[m, 2] <= stop:
                    close_out(pos, stop, d, "stop_same_minute")
                    continue
                for k in range(m + 1, N_MIN):
                    ok, lk = a[k, 0], a[k, 2]
                    if np.isfinite(ok) and ok <= stop:
                        close_out(pos, float(ok), d, "stop")
                        break
                    if np.isfinite(lk) and lk <= stop:
                        close_out(pos, stop, d, "stop")
                        break
            # robustness (fallback_daily): a candidate the minute archive lacks is not dropped —
            # it is judged by the qs-3sbv close-confirmed daily rule and entered at the close
            daily_fb.sort(
                key=lambda jj: -(cx.score[d, jj] if np.isfinite(cx.score[d, jj]) else -9.0)
            )
            for j in daily_fb:
                if j in book:
                    continue
                c_, o_, h_, l_ = cx.dc[d, j], cx.do[d, j], cx.dh[d, j], cx.dl[d, j]
                adr = cx.adrprev[d, j]
                if not all(np.isfinite(x) for x in (c_, o_, h_, l_, adr)) or l_ <= 0:
                    continue
                width = c_ / l_ - 1.0
                if not 0.005 <= width <= min(0.5 * adr, p.stop_cap):
                    continue
                if cx.ctx[d, j]:
                    touch = bool(cx.touch3[d, j]) or l_ <= cx.e9prev[d, j]
                    ok_ = touch and c_ > cx.dh[d - 1, j] and c_ > o_
                else:
                    ok_ = (
                        cx.dvol[d, j] >= 3.0 * cx.v50prev[d, j]
                        and cx.ddv[d, j] >= 100e6
                        and (c_ - l_) >= 0.5 * (h_ - l_)
                    )
                if not ok_:
                    continue
                w = min(risk / width, p.max_w, p.gross - used)
                if w < 0.02:
                    break
                sh = w * eq_prev / c_
                cash -= sh * c_ * (1 + fee)
                used += w
                stats["fallback_entries"] = stats.get("fallback_entries", 0) + 1
                book[j] = _Pos(
                    j=j,
                    d0=d,
                    setup="daily_fb",
                    entry=c_,
                    stop=l_,
                    stop0=l_,
                    shares=sh,
                    shares0=sh,
                    last=c_,
                )
        for j in list(book):
            pos = book[j]
            c = cx.dc[d, j]
            if not np.isfinite(c):
                continue
            pos.last = c
            tr = trail[d, j]
            if pos.be and np.isfinite(tr) and c < tr:
                close_out(pos, c, d, "trail")
                continue
            r_now = (c - pos.entry) / (pos.entry - pos.stop0)
            e9 = e9d[d, j]
            if pos.partials < 2 and r_now >= 3.0 and np.isfinite(e9) and c >= 1.15 * e9:
                qty = min(0.2 * pos.shares0, pos.shares)
                pos.shares -= qty
                pos.proceeds += qty * c
                cash += qty * c * (1 - fee)
                pos.partials += 1
            if d - pos.d0 >= 2 and np.isfinite(e9) and e9 > pos.entry and not pos.be:
                pos.be = True
                pos.stop = max(pos.stop, pos.entry)
        equity[d] = cash + sum(q.shares * q.last for q in book.values())
    return {
        "equity": pd.Series(equity, index=cx.days),
        "trades": pd.DataFrame(trades),
        "coverage": stats,
    }


# --------------------------------------------------------------------------- run


def _honest_prior(root: Any) -> tuple[int, float | None]:
    """``family_history`` plus every charge-only row on top of the union charge.

    ``_cumulative_trials`` takes ``max(union, lineage)``, which forgives a charge-only row
    written after the family's union rows (qs-tkjo, probe ``tests/probes/test_qs_tkjo.py``);
    those rows are by construction not embedded in any union row, so they are added here."""
    from quant.experiment.ledger import family_history, load_ledger

    prior, sr_std = family_history(root, FAMILY)
    led = load_ledger(root)
    rows = led[led["family"] == FAMILY] if "family" in led.columns else led.iloc[:0]
    if "charge_only" in rows.columns:
        charged = rows[rows["charge_only"].fillna(False).astype(bool)]
        union = pd.to_numeric(rows.get("n_trials_effective"), errors="coerce").max()
        prior = int(max(union if np.isfinite(union) else 0, 0) + charged["n_trials"].sum())
    return prior, sr_std


def run(*, write_ledger: bool) -> None:
    from quant.experiment.gates import deflated_sharpe_gate
    from quant.experiment.ledger import LedgerRoot

    base = MParams()
    cx = load(base)
    print(
        f"days {len(cx.days)} names {len(cx.codes)} minute symbol-days {len(cx.minutes)}",
        flush=True,
    )
    report: dict[str, Any] = {
        "family": FAMILY,
        "is": [M_START, IS_END],
        "oos": [OOS_START, D_END],
        "minute_symbol_days": len(cx.minutes),
        "qa_dropped": len(cx.qa_drop),
        "qa_drop_sample": cx.qa_drop[:40],
    }

    def evaluate(p: MParams) -> dict[str, Any]:
        sim = simulate(cx, p)
        r = sim["equity"].pct_change().fillna(0.0)
        yearly = (1 + r).groupby(r.index.year).prod() - 1
        return {
            "params": asdict(p),
            "full": daily._stats(r),
            "is": daily._stats(r.loc[M_START:IS_END]),
            "oos": daily._stats(r.loc[OOS_START:D_END]),
            "yearly": {int(k): round(float(v), 4) for k, v in yearly.items()},
            "trades": daily.trade_summary(sim["trades"]),
            "coverage": sim["coverage"],
            "_r": r,
            "_trades": sim["trades"],
        }

    # causality: truncating every input at T reproduces the full run's equity before T
    cut = int(cx.days.get_indexer([pd.Timestamp("2021-01-04", tz="UTC")])[0])
    t = replace(
        cx,
        days=cx.days[:cut],
        dc=cx.dc[:cut],
        do=cx.do[:cut],
        dl=cx.dl[:cut],
        ctx=cx.ctx[:cut],
        ep_gap=cx.ep_gap[:cut],
        touch3=cx.touch3[:cut],
        e9prev=cx.e9prev[:cut],
        adrprev=cx.adrprev[:cut],
        v50prev=cx.v50prev[:cut],
        score=cx.score[:cut],
        mkt=cx.mkt[:cut],
        ema={k: v[:cut] for k, v in cx.ema.items()},
        scale=cx.scale[:cut],
        minutes={k: v for k, v in cx.minutes.items() if k[0] < cut},
    )
    full_eq = simulate(cx, base)["equity"].iloc[: cut - 1].to_numpy()
    trunc_eq = simulate(t, base)["equity"].iloc[: cut - 1].to_numpy()
    report["truncation_invariance"] = bool(np.allclose(full_eq, trunc_eq))
    print("truncation invariance:", report["truncation_invariance"], flush=True)

    res = {"baseline_cons": evaluate(base), "baseline_opt": evaluate(replace(base, bracket="opt"))}
    for fh, mf, span, cap in itertools.product([False, True], [True, False], [9, 21], [0.05, 0.03]):
        key = f"g_fh{int(fh)}_mkt{int(mf)}_ema{span}_cap{int(cap * 100)}"
        res[key] = evaluate(
            replace(base, first_hour=fh, market_filter=mf, trail_span=span, stop_cap=cap)
        )
    for k, v in res.items():
        tr = v["trades"]
        print(
            f"{k:28s} IS {v['is']['sharpe']:+.2f}  OOS {v['oos']['sharpe']:+.2f} "
            f"(cagr {v['oos']['cagr']:+.1%})  full {v['full']['sharpe']:+.2f} "
            f"n={tr.get('n')} win={tr.get('win_rate', 0):.2f} R={tr.get('avg_R', 0):+.3f} "
            f"cov={v['coverage']}",
            flush=True,
        )
    # cost sensitivity on the decision bracket: minute stops are ~1% wide, so a round trip
    # costs a large share of 1R — the result must survive realistic small-cap slippage.
    for fee in (10.0, 40.0):
        res[f"baseline_fee{int(fee)}"] = evaluate(replace(base, fee_bps=fee))
    grid = [k for k in res if k.startswith("g_")]
    pick = max(grid, key=lambda k: res[k]["is"]["sharpe"])
    n_new = len(grid) + 2  # grid + baseline + opt bracket (fee variants are not alternatives)
    prior, sr_std = _honest_prior(LedgerRoot.canonical())
    n_total = prior + n_new
    g = deflated_sharpe_gate(res[pick]["_r"].loc[OOS_START:D_END], n_total, trials_sr_std=sr_std)
    gb = deflated_sharpe_gate(
        res["baseline_cons"]["_r"].loc[OOS_START:D_END], n_total, trials_sr_std=sr_std
    )
    oos = pd.Series({k: res[k]["oos"]["sharpe"] for k in grid})
    report["walk_forward"] = {
        "picked_on_is": pick,
        "is_sharpe": res[pick]["is"]["sharpe"],
        "oos": res[pick]["oos"],
        "dsr": {"prob": g.detail.get("prob"), "msg": g.message},
        "baseline_oos_dsr": {"prob": gb.detail.get("prob"), "msg": gb.message},
        "n_trials_charged": n_new,
        "family_prior": prior,
        "n_total": n_total,
        "oos_rank_of_pick": int((oos > oos[pick]).sum() + 1),
        "is_oos_corr": float(pd.Series({k: res[k]["is"]["sharpe"] for k in grid}).corr(oos)),
    }
    print(json.dumps(report["walk_forward"], indent=1, default=str), flush=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    res["baseline_cons"]["_trades"].to_csv(CACHE / "minute_baseline_trades.csv", index=False)
    res[pick]["_trades"].to_csv(CACHE / "minute_picked_trades.csv", index=False)
    pd.DataFrame({k: v["_r"] for k, v in res.items()}).to_parquet(CACHE / "minute_returns.parquet")
    report["results"] = {
        k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in res.items()
    }
    if write_ledger:
        from quant.experiment.ledger import record_charge_only

        record_charge_only(
            exp_id=f"{FAMILY}__minute_wf_qs-a1kv",
            family=FAMILY,
            n_trials=n_new,
            provenance="research/martin_luk_minute_results.json",
            source_script="research/martin_luk_minute_e2e.py",
            root=LedgerRoot.canonical(),
            note=f"minute-entry sim (Alpaca SIP): {len(grid)}-config WF grid + baseline + opt "
            f"bracket; picked {pick}, OOS Sharpe {res[pick]['oos']['sharpe']:.2f}, "
            f"DSR p {g.detail.get('prob')}",
            stack="alpha",
            market="us.stock",
        )
    OUT.write_text(json.dumps(report, indent=1, default=str))
    print(f"wrote {OUT}")


def robust() -> None:
    """Missing-minute bias bound: the baseline with missing symbol-days kept via daily execution."""
    base = MParams()
    cx = load(base)
    out: dict[str, Any] = {}
    for name, p in (
        ("minute_only", base),
        ("with_daily_fallback", replace(base, fallback_daily=True)),
    ):
        sim = simulate(cx, p)
        r = sim["equity"].pct_change().fillna(0.0)
        out[name] = {
            "full": daily._stats(r),
            "is": daily._stats(r.loc[M_START:IS_END]),
            "oos": daily._stats(r.loc[OOS_START:D_END]),
            "coverage": sim["coverage"],
            "trades": daily.trade_summary(sim["trades"]),
        }
        print(name, json.dumps({k: out[name][k] for k in ("full", "oos", "coverage")}, default=str))
    (OUT.parent / "martin_luk_minute_robust.json").write_text(
        json.dumps(out, indent=1, default=str)
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "robust"])
    ap.add_argument("--no-ledger", action="store_true")
    a = ap.parse_args()
    if a.cmd == "robust":
        robust()
    else:
        run(write_ledger=not a.no_ledger)


if __name__ == "__main__":
    main()
