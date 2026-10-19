"""qs-a1kv: Martin Luk swing system with HOURLY intraday execution + honest walk-forward.

The daily close-confirmed translation was a clean REJECT (qs-3sbv, ``research/rejected/
martin_luk_swing.md``); its biggest gap to the claim was execution — Martin enters intraday
on a reversal through the prior bar's high and puts the stop at the day's low *so far*. This
re-runs the same daily context with entries/stops on hourly bars from xch's shared mirror
(contract ``us.intraday_1h_shared``, 2020-10 →, read via ``quant.data.shared_intraday``).

Predeclared (written before the first run)
------------------------------------------
* daily context, known at the PRIOR close d-1 (same definitions as qs-3sbv): 20d median raw
  $vol >= $50M, close >= $3, ADR20 >= 5%; EMA9 > EMA21 > EMA50 with EMA21 rising; >= +30% off
  the 63d low; close within one ADR of EMA9.
* **pullback/breakout** trigger on day d: the name touched EMA9 (daily low <= EMA9 in the
  last 3 sessions, or today's running hourly low <= EMA9_{d-1}); then an hourly bar trades
  above the previous hourly bar's high → buy-stop fill at max(bar open, prev high).
* **EP** trigger: open >= 1.10 x C_{d-1} and the first hourly bar trades >= 1x the 50d average
  DAILY volume ("巨量"); from the second bar on, a bar above the previous bar's high.
* stop = the day's low so far, width <= cap (default min(ADR/2, 5%)) and >= 0.5%. Ordering
  inside the trigger bar is unknowable on hourly bars, so two brackets:
  ``cons`` — stop = lows of bars BEFORE the trigger bar (prev bar may be yesterday's last);
  if the trigger bar's own low is below it, assume it came after the fill → stopped out at
  the stop in that bar. ``opt`` — the trigger bar's low happened first (stop includes it).
  ``cons`` is the decision bracket.
* stops are checked bar by bar (gap through at the bar open, else filled at the stop);
  breakeven / trail / partial run at the daily close exactly as in qs-3sbv.
* 0.5% equity risk, <= 25% per name, <= 100% gross; QQQ regime from the prior close.
* costs 20 bps per side.

Walk-forward: a 16-config grid {entry window: all bars | first two bars} x {regime on/off} x
{trail EMA9/EMA21} x {stop cap 5%/3%}, picked on IS 2020-10-12..2023-06-30 by Sharpe and
judged on OOS 2023-07-03..2026-07-02. Every config, the predeclared baseline and the ``opt``
bracket are charged as trials to family ``martin_luk_swing`` (VectorEngine cannot price
intrabar fills, so the charge goes through ``record_charge_only`` and the statistic is the same
``deflated_sharpe_gate`` with the family's cumulative N).

Usage::

    # fornax (where the mirror lives), from a checkout of this branch
    python research/martin_luk_hourly_e2e.py build --out ~/workspace/zc/bscratch/qs-a1kv
    # local, panels rsynced to .baseline_cache/qs-a1kv
    uv run python research/martin_luk_hourly_e2e.py run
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

CACHE = Path(__file__).resolve().parents[1] / ".baseline_cache" / "qs-a1kv"
OUT = Path(__file__).resolve().parent / "martin_luk_hourly_results.json"
FAMILY = "martin_luk_swing"
H_START = "2020-10-12"
IS_END = "2023-06-30"
OOS_START = "2023-07-03"
D_END = "2026-07-02"


@dataclass(frozen=True)
class HParams:
    risk: float = 0.005
    max_w: float = 0.25
    gross: float = 1.0
    min_dv: float = 50e6
    min_px: float = 3.0
    min_adr: float = 0.05
    stop_cap: float = 0.05
    market_filter: bool = True
    first_two_bars: bool = False
    trail_span: int = 9
    bracket: str = "cons"  # "cons" | "opt"
    fee_bps: float = 20.0


# --------------------------------------------------------------------------- build (fornax)


def build(out: Path) -> None:
    from quant.data.shared_intraday import shared_intraday_1h_panels

    codes = list(pd.read_parquet(out.parent / "qs-3sbv" / "close.parquet").columns)
    panels = shared_intraday_1h_panels(codes, start=H_START, end="2026-07-03")
    for f, p in panels.items():
        p.astype("float32").to_parquet(out / f"h_{f}.parquet")
    c = panels["close"]
    print(
        f"hourly panels {c.shape} {c.index.min()}..{c.index.max()}; "
        f"{len(codes) - c.shape[1]} of {len(codes)} universe names absent from the mirror"
    )


# --------------------------------------------------------------------------- data


@dataclass
class Data:
    days: pd.DatetimeIndex
    dc: np.ndarray  # daily close / open / high / low / volume (adjusted)
    do: np.ndarray
    dh: np.ndarray
    dl: np.ndarray
    dv: np.ndarray
    ctx: np.ndarray  # context known at prior close, aligned to day d
    ep_ok: np.ndarray
    touch3: np.ndarray
    e9prev: np.ndarray
    adrprev: np.ndarray
    v50prev: np.ndarray
    score: np.ndarray
    mkt: np.ndarray
    ema: dict[int, np.ndarray]
    hrows: np.ndarray  # hourly row -> day index
    day_start: np.ndarray  # first hourly row of each day (len days+1, CSR style)
    ho: np.ndarray
    hh: np.ndarray
    hl: np.ndarray
    hc: np.ndarray
    hv: np.ndarray
    codes: list[str]


def load(p: HParams) -> Data:
    b = daily.load_bundle()
    hc = pd.read_parquet(CACHE / "h_close.parquet").astype("float64")
    codes = list(hc.columns)
    b = {k: (v if k == "qqq" else v.reindex(columns=codes)) for k, v in b.items()}
    days_all = b["close"].index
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
    mkt = ((q > q21) & (q9 > q21)).astype(bool)

    def prev(x: pd.DataFrame | pd.Series) -> Any:
        return x.shift(1)

    days = days_all[(days_all >= H_START) & (days_all <= D_END)]
    sel = days_all.get_indexer(days)

    def arr(x: pd.DataFrame) -> np.ndarray:
        return x.to_numpy()[sel]

    ctx = prev(elig & trend & run & not_ext).fillna(False)
    ep_ok = prev(elig).fillna(False)
    # hourly rows -> day index (by New-York session date), CSR offsets
    ts = hc.index.tz_convert("America/New_York")
    sdate = pd.DatetimeIndex(ts.date).tz_localize("UTC")
    keep = sdate.isin(days)
    hfr = {
        f: pd.read_parquet(CACHE / f"h_{f}.parquet").astype("float64").loc[keep]
        for f in ("open", "high", "low", "close", "volume")
    }
    hrows = days.get_indexer(sdate[keep])
    day_start = np.searchsorted(hrows, np.arange(len(days) + 1))
    ema = {s: arr(daily._ema(c, s)) for s in (9, 21)}
    return Data(
        days=days,
        dc=arr(c),
        do=arr(o),
        dh=arr(h),
        dl=arr(lo),
        dv=arr(v),
        ctx=arr(ctx),
        ep_ok=arr(ep_ok),
        touch3=arr(prev(touch3).fillna(False)),
        e9prev=arr(prev(e9)),
        adrprev=arr(prev(adr)),
        v50prev=arr(v.rolling(50, min_periods=30).mean().shift(1)),
        score=arr(prev(c / c.shift(63) - 1.0)),
        mkt=prev(mkt).reindex(days).fillna(False).to_numpy(),
        ema=ema,
        hrows=hrows,
        day_start=day_start,
        ho=hfr["open"][codes].to_numpy(),
        hh=hfr["high"][codes].to_numpy(),
        hl=hfr["low"][codes].to_numpy(),
        hc=hfr["close"][codes].to_numpy(),
        hv=hfr["volume"][codes].to_numpy(),
        codes=codes,
    )


# --------------------------------------------------------------------------- simulator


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


def _first_trigger(
    dd: Data, d: int, j: int, p: HParams, ep: bool
) -> tuple[int, float, float] | None:
    """First hourly entry on day d for name j → (bar row, fill, stop) or None."""
    s, e = dd.day_start[d], dd.day_start[d + 1]
    if e - s < 2:
        return None
    e9, adr = dd.e9prev[d, j], dd.adrprev[d, j]
    if not np.isfinite(e9) or not np.isfinite(adr):
        return None
    cap = min(0.5 * adr, p.stop_cap)
    touched = bool(dd.touch3[d, j])
    low_before = dd.hl[s - 1, j] if s > 0 and np.isfinite(dd.hl[s - 1, j]) else np.inf
    prev_high = dd.hh[s - 1, j] if s > 0 else np.nan
    last_bar = s + (2 if p.first_two_bars else e - s - 1)  # no entries on the 15:30 bar
    for r in range(s, min(e - 1, last_bar)):
        o, hi, lo = dd.ho[r, j], dd.hh[r, j], dd.hl[r, j]
        if not np.isfinite(hi):
            continue
        k = r - s
        armed = (k >= 1) if ep else (touched or (np.isfinite(lo) and lo <= e9))
        if ep and k == 0:
            pass
        elif armed and np.isfinite(prev_high) and hi > prev_high and o <= e9 * (1 + adr) * 1.5:
            fill = max(o, prev_high)
            stop = min(low_before, lo) if p.bracket == "opt" else low_before
            width = fill / stop - 1.0 if np.isfinite(stop) and stop > 0 else np.inf
            if 0.005 <= width <= cap:
                return r, fill, stop
        if not ep and np.isfinite(lo) and lo <= e9:
            touched = True
        low_before = min(low_before, lo) if np.isfinite(lo) else low_before
        prev_high = hi
    return None


def simulate(dd: Data, p: HParams) -> dict[str, Any]:
    n_days, n = dd.dc.shape
    fee = p.fee_bps / 1e4
    trail = dd.ema[p.trail_span]
    e9d = dd.ema[9]
    equity = np.ones(n_days)
    cash = 1.0
    book: dict[int, _Pos] = {}
    trades: list[dict[str, Any]] = []
    streak = 0
    pause = 0

    def close_out(pos: _Pos, px: float, d: int, why: str) -> None:
        nonlocal cash, streak, pause
        cash += pos.shares * px * (1 - fee)
        avg_exit = (pos.proceeds + pos.shares * px) / pos.shares0
        r_mult = (avg_exit - pos.entry) / (pos.entry - pos.stop0)
        trades.append(
            {
                "code": dd.codes[pos.j],
                "setup": pos.setup,
                "entry_date": str(dd.days[pos.d0].date()),
                "exit_date": str(dd.days[d].date()),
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

    def stop_hit(pos: _Pos, d: int, from_row: int) -> float | None:
        s, e = dd.day_start[d], dd.day_start[d + 1]
        j = pos.j
        rows = range(max(s, from_row), e)
        if e - s == 0 or not np.isfinite(dd.hl[s:e, j]).any():  # no hourly: daily fallback
            o, lo = dd.do[d, j], dd.dl[d, j]
            if np.isfinite(o) and o <= pos.stop:
                return float(o)
            return pos.stop if np.isfinite(lo) and lo <= pos.stop else None
        for r in rows:
            o, lo = dd.ho[r, j], dd.hl[r, j]
            if np.isfinite(o) and o <= pos.stop:
                return float(o)
            if np.isfinite(lo) and lo <= pos.stop:
                return pos.stop
        return None

    for d in range(1, n_days):
        # ---- 1) intraday stops on carried positions
        for j in list(book):
            px = stop_hit(book[j], d, 0)
            if px is not None:
                close_out(book[j], px, d, "stop")
        # ---- 2) new intraday entries (capital from the prior close; exits free cash at close)
        eq_prev = equity[d - 1]
        if pause > 0:
            pause -= 1
        elif (dd.mkt[d] or not p.market_filter) and eq_prev > 0:
            gap = dd.do[d] >= 1.10 * dd.dc[d - 1]
            s = dd.day_start[d]
            first_vol = dd.hv[s] if dd.day_start[d + 1] > s else np.full(n, np.nan)
            ep_c = dd.ep_ok[d] & gap & (first_vol >= dd.v50prev[d])
            cands = np.flatnonzero(dd.ctx[d] | ep_c)
            fills = []
            for j in cands:
                if j in book:
                    continue
                trig = _first_trigger(dd, d, j, p, ep=bool(ep_c[j]) and not bool(dd.ctx[d, j]))
                if trig is not None:
                    sc = dd.score[d, j]
                    fills.append((trig[0], -(sc if np.isfinite(sc) else -9.0), j, trig))
            fills.sort()
            used = sum(pos.shares * pos.last for pos in book.values()) / eq_prev
            risk = p.risk * (0.5 if streak >= 3 else 1.0)
            for _, _, j, (row, fill, stop) in fills:
                w = min(risk / (fill / stop - 1.0), p.max_w, p.gross - used)
                if w < 0.02:
                    break
                sh = w * eq_prev / fill
                cash -= sh * fill * (1 + fee)
                used += w
                pos = _Pos(
                    j=j,
                    d0=d,
                    setup="ep" if not dd.ctx[d, j] else "pb",
                    entry=fill,
                    stop=stop,
                    stop0=stop,
                    shares=sh,
                    shares0=sh,
                    last=fill,
                )
                book[j] = pos
                lo_trig = dd.hl[row, j]
                if p.bracket == "cons" and np.isfinite(lo_trig) and lo_trig <= stop:
                    close_out(pos, stop, d, "stop_same_bar")
                    continue
                px = stop_hit(pos, d, row + 1)
                if px is not None:
                    close_out(pos, px, d, "stop")
        # ---- 3) daily-close management (identical to qs-3sbv)
        for j in list(book):
            pos = book[j]
            c = dd.dc[d, j]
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
        equity[d] = cash + sum(pos.shares * pos.last for pos in book.values())
    return {"equity": pd.Series(equity, index=dd.days), "trades": pd.DataFrame(trades)}


# --------------------------------------------------------------------------- run


def _window(r: pd.Series, a: str, b: str) -> pd.Series:
    return r.loc[a:b]


def run(*, write_ledger: bool = True) -> None:
    from quant.experiment.gates import deflated_sharpe_gate
    from quant.experiment.ledger import LedgerRoot, family_history

    base = HParams()
    dd = load(base)
    print(
        f"days {len(dd.days)} {dd.days[0].date()}..{dd.days[-1].date()} names {len(dd.codes)} "
        f"hourly rows {len(dd.hrows)}"
    )
    report: dict[str, Any] = {"family": FAMILY, "is": [H_START, IS_END], "oos": [OOS_START, D_END]}

    def evaluate(p: HParams) -> dict[str, Any]:
        sim = simulate(dd, p)
        r = sim["equity"].pct_change().fillna(0.0)
        yearly = (1 + r).groupby(r.index.year).prod() - 1
        return {
            "params": asdict(p),
            "full": daily._stats(r),
            "is": daily._stats(_window(r, H_START, IS_END)),
            "oos": daily._stats(_window(r, OOS_START, D_END)),
            "yearly": {int(k): round(float(v), 4) for k, v in yearly.items()},
            "trades": daily.trade_summary(sim["trades"]),
            "_r": r,
            "_trades": sim["trades"],
        }

    # causality: a run truncated at T must reproduce the full run's equity before T
    cut = dd.days.get_loc(pd.Timestamp("2023-01-03", tz="UTC"))
    full_eq = simulate(dd, base)["equity"]
    dt_ = replace(
        dd,
        days=dd.days[:cut],
        dc=dd.dc[:cut],
        do=dd.do[:cut],
        dh=dd.dh[:cut],
        dl=dd.dl[:cut],
        dv=dd.dv[:cut],
        ctx=dd.ctx[:cut],
        ep_ok=dd.ep_ok[:cut],
        touch3=dd.touch3[:cut],
        e9prev=dd.e9prev[:cut],
        adrprev=dd.adrprev[:cut],
        v50prev=dd.v50prev[:cut],
        score=dd.score[:cut],
        mkt=dd.mkt[:cut],
        ema={k: v[:cut] for k, v in dd.ema.items()},
        day_start=dd.day_start[: cut + 1],
    )
    trunc_eq = simulate(dt_, base)["equity"]
    same = bool(
        np.allclose(full_eq.iloc[: cut - 1].to_numpy(), trunc_eq.iloc[: cut - 1].to_numpy())
    )
    report["truncation_invariance"] = same
    print("truncation invariance:", same)

    # survivorship control: the hourly mirror holds only names listed when it was pulled (all
    # 758 names delisted inside the window are absent). Re-run the qs-3sbv daily book (stop
    # orders) on the same window over ALL names vs the hourly-covered names only: the gap is
    # the bias the hourly universe carries.
    b = daily.load_bundle()
    b = {k: v.loc["2020-05-01":D_END] for k, v in b.items()}
    surv = {}
    for label, cols in (("all_names", list(b["close"].columns)), ("hourly_covered", dd.codes)):
        bb = {k: (v if k == "qqq" else v[cols]) for k, v in b.items()}
        sim = daily.simulate(bb, daily.Params(stop_mode="intraday"))
        r = sim["equity"].pct_change().fillna(0.0)
        surv[label] = {
            "full": daily._stats(_window(r, H_START, D_END)),
            "oos": daily._stats(_window(r, OOS_START, D_END)),
            "trades": daily.trade_summary(sim["trades"]).get("avg_R"),
        }
    report["survivorship_control_daily_book"] = surv
    print("survivorship control:", json.dumps(surv, default=str))

    res = {"baseline_cons": evaluate(base), "baseline_opt": evaluate(replace(base, bracket="opt"))}
    grid = list(itertools.product([False, True], [True, False], [9, 21], [0.05, 0.03]))
    for ftb, mf, span, cap in grid:
        key = f"g_ftb{int(ftb)}_mkt{int(mf)}_ema{span}_cap{int(cap * 100)}"
        res[key] = evaluate(
            replace(base, first_two_bars=ftb, market_filter=mf, trail_span=span, stop_cap=cap)
        )
    for k, v in res.items():
        t = v["trades"]
        print(
            f"{k:28s} IS {v['is']['sharpe']:+.2f}  OOS {v['oos']['sharpe']:+.2f} "
            f"(cagr {v['oos']['cagr']:+.1%})  full {v['full']['sharpe']:+.2f}  n={t.get('n')} "
            f"win={t.get('win_rate', 0):.2f} R={t.get('avg_R', 0):+.3f}"
        )

    grid_keys = [k for k in res if k.startswith("g_")]
    pick = max(grid_keys, key=lambda k: res[k]["is"]["sharpe"])
    n_new = len(grid_keys) + 2  # grid + baseline + opt bracket
    prior, sr_std = family_history(LedgerRoot.canonical(), FAMILY)
    n_total = prior + n_new
    oos_r = _window(res[pick]["_r"], OOS_START, D_END)
    g = deflated_sharpe_gate(oos_r, n_total, trials_sr_std=sr_std)
    base_g = deflated_sharpe_gate(
        _window(res["baseline_cons"]["_r"], OOS_START, D_END), n_total, trials_sr_std=sr_std
    )
    report["walk_forward"] = {
        "picked_on_is": pick,
        "is_sharpe": res[pick]["is"]["sharpe"],
        "oos": res[pick]["oos"],
        "dsr": {"prob": g.detail.get("prob"), "msg": g.message},
        "baseline_oos_dsr": {"prob": base_g.detail.get("prob"), "msg": base_g.message},
        "n_trials_charged": n_new,
        "family_prior": prior,
        "n_total": n_total,
        "oos_rank_of_pick": int(
            sorted((res[k]["oos"]["sharpe"] for k in grid_keys), reverse=True).index(
                res[pick]["oos"]["sharpe"]
            )
            + 1
        ),
        "is_oos_corr": float(
            pd.Series({k: res[k]["is"]["sharpe"] for k in grid_keys}).corr(
                pd.Series({k: res[k]["oos"]["sharpe"] for k in grid_keys})
            )
        ),
    }
    print(json.dumps(report["walk_forward"], indent=1, default=str))
    res[pick]["_trades"].to_csv(CACHE / "picked_trades.csv", index=False)
    report["results"] = {
        k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in res.items()
    }
    if write_ledger:
        _charge(n_new, pick, res[pick]["oos"]["sharpe"], g.detail.get("prob"))
    OUT.write_text(json.dumps(report, indent=1, default=str))
    print(f"wrote {OUT}")


def _charge(n_new: int, pick: str, oos_sharpe: float, prob: object) -> None:
    from quant.experiment.ledger import LedgerRoot, record_charge_only

    record_charge_only(
        exp_id=f"{FAMILY}__hourly_wf_qs-a1kv",
        family=FAMILY,
        n_trials=n_new,
        provenance="research/martin_luk_hourly_results.json",
        source_script="research/martin_luk_hourly_e2e.py",
        root=LedgerRoot.canonical(),
        note=f"hourly intraday-execution sim: {n_new - 2}-config WF grid + baseline + opt "
        f"bracket; VectorEngine cannot price intrabar fills. picked {pick}, "
        f"OOS Sharpe {oos_sharpe:.2f}, DSR p {prob}",
        stack="alpha",
        market="us.stock",
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "run"])
    ap.add_argument("--out", type=Path, default=Path("~/workspace/zc/bscratch/qs-a1kv"))
    ap.add_argument("--no-ledger", action="store_true", help="compute only; charge trials later")
    a = ap.parse_args()
    if a.cmd == "build":
        out = a.out.expanduser()
        out.mkdir(parents=True, exist_ok=True)
        build(out)
    else:
        run(write_ledger=not a.no_ledger)


if __name__ == "__main__":
    main()
