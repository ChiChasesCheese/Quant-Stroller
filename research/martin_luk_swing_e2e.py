"""qs-3sbv: Martin Luk's swing system (2025 USIC stock-division winner) — daily-bar honest test.

Source: Douyin @投机实验室 aweme 7696725295564016939 (ASR transcript distilled in
``research/rejected/martin_luk_swing.md``). Claimed 2025: 940 trades, 731 losers (~22% win rate),
avg loss ~2%, avg win ~14%, +969.8% on the year.

What is testable on daily bars (and what is not)
------------------------------------------------
Martin's entries are intraday (1/5/15-min V-reversal through the prior bar's high, opening-range
breaks). The fornax intraday lake only covers ~545 large caps, not his small/mid-cap universe, so
the gate-of-record is a **close-confirmed daily translation** of the same rules, all fills at
the close (MOC), which makes ``VectorEngine``'s close-to-close accounting exact:

* universe (PIT, survivorship-free broad US common stock incl. delisted, built by
  ``martin_luk_swing_panels.py``): 20d-median raw $vol >= $50M, close >= $3, ADR20 >= 5%;
* **pullback/breakout** trigger: EMA9 > EMA21 > EMA50 with EMA21 rising, up >= 30% off the 63d
  low, low touched EMA9 within the last 3 sessions, close within one ADR of EMA9 (not extended),
  green day closing above the prior day's high;
* **EP** trigger: open gap >= 10% on >= 3x 50d volume and >= $100M traded, close in the upper
  half of the day's range;
* stop = the entry day's low ("当天最低点"); trade only if stop width <= min(ADR/2, 5%);
* size = 0.5% equity risk / stop width, capped at 25% per name and 100% gross (no margin);
  risk halves after 3 straight losers, 2-day pause after 5;
* breakeven once EMA9 > entry (from day 2); then exit on the first close below EMA9; sell 20%
  of the original position (max twice) when >= 3R and close >= 1.15 x EMA9;
* new entries only when QQQ > its EMA21 and QQQ EMA9 > EMA21 ("指数回到向上的 9/21EMA").

All rules were fixed from the transcript before the first run (no tuning). ``stop_mode=
"intraday"`` re-runs the same book with true stop orders (gap-through at the open, else filled
at the stop) — the faithful execution of "能亏多少自己定" — as a sensitivity: VectorEngine cannot
price intrabar fills, so that variant is judged with the same DSR statistic outside the harness.

Run (local; panels rsynced to ``.baseline_cache/qs-3sbv``)::

    uv run python research/martin_luk_swing_e2e.py
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

CACHE = Path(__file__).resolve().parents[1] / ".baseline_cache" / "qs-3sbv"
OUT = Path(__file__).resolve().parent / "martin_luk_swing_results.json"
FAMILY = "martin_luk_swing"
N_TRIALS = 6  # predeclared variant count for this family (see VARIANTS)
FEE_BPS = 20.0  # per side; small/mid-cap momentum names, MOC + stop-market slippage


@dataclass(frozen=True)
class Params:
    risk: float = 0.005
    max_w: float = 0.25
    gross: float = 1.0
    min_dv: float = 50e6
    min_px: float = 3.0
    min_adr: float = 0.05
    max_stop: float = 0.05
    market_filter: bool = True
    pullback: bool = True
    ep: bool = True
    stop_mode: str = "close"  # "close" (gate-of-record) | "intraday" (stop orders)
    fee_bps: float = FEE_BPS  # sim-internal (sizing equity + diagnostics only)


# --------------------------------------------------------------------------- data


def load_bundle(*, rescue: bool = False) -> dict[str, pd.DataFrame]:
    """Gated panels aligned to the QQQ trading calendar (drops vendor off-calendar rows)."""
    etf = pd.read_parquet(CACHE / "etf_close.parquet")
    cal = etf["QQQ"].dropna().index
    out: dict[str, pd.DataFrame] = {}
    for f in ("open", "high", "low", "close", "volume"):
        p = pd.read_parquet(CACHE / f"{f}.parquet").astype("float64")
        if rescue:
            r = pd.read_parquet(CACHE / f"rescue_{f}.parquet").astype("float64")
            p = pd.concat([p, r], axis=1)
        out[f] = p.reindex(cal)
    dv = pd.read_parquet(CACHE / "dollar_volume.parquet").astype("float64")
    out["dollar_volume"] = dv.reindex(index=cal, columns=out["close"].columns)
    out["qqq"] = etf[["QQQ"]].reindex(cal).astype("float64")
    # a column with no data on the calendar is noise for every downstream panel op
    live = out["close"].columns[out["close"].notna().any().to_numpy()]
    return {k: (v if k == "qqq" else v[live]) for k, v in out.items()}


# --------------------------------------------------------------------------- signals


def _ema(x: pd.DataFrame, span: int) -> pd.DataFrame:
    return x.ewm(span=span, adjust=False, min_periods=span).mean()


def setups(bundle: dict[str, pd.DataFrame], p: Params) -> dict[str, pd.DataFrame]:
    """Close-of-day-t setup flags; every input is known at the close of t (strictly causal)."""
    c, o, h, lo, v = (bundle[k] for k in ("close", "open", "high", "low", "volume"))
    dv = bundle["dollar_volume"]
    e9, e21, e50 = _ema(c, 9), _ema(c, 21), _ema(c, 50)
    adr = (h / lo - 1.0).rolling(20, min_periods=15).mean()
    dv20 = dv.rolling(20, min_periods=15).median()
    elig = (dv20 >= p.min_dv) & (c >= p.min_px) & (adr >= p.min_adr)
    dist = c / lo - 1.0
    okstop = (dist <= np.minimum(0.5 * adr, p.max_stop)) & (dist >= 0.005)

    trend = (e9 > e21) & (e21 > e50) & (e21 > e21.shift(5))
    run = c >= 1.30 * lo.rolling(63, min_periods=40).min()
    not_ext = c <= e9 * (1.0 + adr)
    touch = (lo <= e9).astype(float).rolling(3, min_periods=1).max() > 0
    trig = (c > h.shift(1)) & (c > o)
    pb = elig & trend & run & not_ext & touch & trig & okstop

    v50 = v.rolling(50, min_periods=30).mean().shift(1)
    rng = (h - lo).replace(0.0, np.nan)
    ep = (
        elig
        & (o >= 1.10 * c.shift(1))
        & (v >= 3.0 * v50)
        & (dv >= 100e6)
        & ((c - lo) >= 0.5 * rng)
        & okstop
    )
    q = bundle["qqq"].iloc[:, 0]
    q9, q21 = q.ewm(span=9, adjust=False).mean(), q.ewm(span=21, adjust=False).mean()
    mkt = ((q > q21) & (q9 > q21)).reindex(c.index).fillna(False)
    return {
        "pb": pb.fillna(False) if p.pullback else pb.fillna(False) & False,
        "ep": ep.fillna(False) if p.ep else ep.fillna(False) & False,
        "e9": e9,
        "score": c / c.shift(63) - 1.0,
        "mkt": mkt.to_frame("mkt"),
    }


# --------------------------------------------------------------------------- book simulator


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
    nan_run: int = 0
    proceeds: float = 0.0  # gross exit value accumulated from partials (for trade R)


def simulate(bundle: dict[str, pd.DataFrame], p: Params) -> dict[str, Any]:
    """Walk the book forward one close at a time. Returns weights (value/equity after the
    close-t trades), the equity path net of sim fees, and the closed-trade list."""
    s = setups(bundle, p)
    idx = bundle["close"].index
    cols = bundle["close"].columns
    px_c = bundle["close"].to_numpy()
    px_o = bundle["open"].to_numpy()
    px_l = bundle["low"].to_numpy()
    ema9 = s["e9"].to_numpy()
    is_pb = s["pb"].to_numpy()
    is_ep = s["ep"].to_numpy()
    score = s["score"].to_numpy()
    mkt_on = s["mkt"]["mkt"].to_numpy()
    fee = p.fee_bps / 1e4
    n_days, n_names = px_c.shape

    wts = np.zeros((n_days, n_names))
    equity = np.ones(n_days)
    cash = 1.0
    book: dict[int, _Pos] = {}
    trades: list[dict[str, Any]] = []
    streak = 0  # consecutive losing trades
    pause = 0

    def close_out(pos: _Pos, px: float, t: int, why: str) -> None:
        nonlocal cash, streak, pause
        cash += pos.shares * px * (1 - fee)
        gross = pos.proceeds + pos.shares * px
        avg_exit = gross / pos.shares0
        r_mult = (avg_exit - pos.entry) / (pos.entry - pos.stop0)
        trades.append(
            {
                "code": str(cols[pos.j]),
                "setup": pos.setup,
                "entry_date": str(idx[pos.d0].date()),
                "exit_date": str(idx[t].date()),
                "days": t - pos.d0,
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

    for t in range(1, n_days):
        # ---- 1) exits on existing positions (entered at an earlier close)
        for j in list(book):
            pos = book[j]
            c = px_c[t, j]
            if np.isnan(c):
                pos.nan_run += 1
                if pos.nan_run > 5:  # delisted / halted: liquidate at last print
                    close_out(pos, pos.last, t, "delist")
                continue
            pos.nan_run = 0
            if p.stop_mode == "intraday":
                o, lo = px_o[t, j], px_l[t, j]
                if not np.isnan(o) and o <= pos.stop:
                    close_out(pos, o, t, "stop_gap")
                    continue
                if not np.isnan(lo) and lo <= pos.stop:
                    close_out(pos, pos.stop, t, "stop")
                    continue
            elif c <= pos.stop:
                close_out(pos, c, t, "stop")
                continue
            pos.last = c
            e9 = ema9[t, j]
            if pos.be and not np.isnan(e9) and c < e9:
                close_out(pos, c, t, "ema9_trail")
                continue
            r_now = (c - pos.entry) / (pos.entry - pos.stop0)
            if pos.partials < 2 and r_now >= 3.0 and not np.isnan(e9) and c >= 1.15 * e9:
                q = min(0.2 * pos.shares0, pos.shares)
                pos.shares -= q
                pos.proceeds += q * c
                cash += q * c * (1 - fee)
                pos.partials += 1
            if t - pos.d0 >= 2 and not np.isnan(e9) and e9 > pos.entry and not pos.be:
                pos.be = True
                pos.stop = max(pos.stop, pos.entry)

        # ---- 2) mark to market
        held = sum(pos.shares * pos.last for pos in book.values())
        eq = cash + held
        equity[t] = eq

        # ---- 3) new entries at this close
        if pause > 0:
            pause -= 1
        elif (mkt_on[t] or not p.market_filter) and eq > 0:
            cand = np.flatnonzero(is_pb[t] | is_ep[t])
            cand = [j for j in cand if j not in book]
            cand.sort(key=lambda j: -(score[t, j] if not np.isnan(score[t, j]) else -9.0))
            used = held / eq
            risk = p.risk * (0.5 if streak >= 3 else 1.0)
            for j in cand:
                c, lo = px_c[t, j], px_l[t, j]
                w = min(risk / (c / lo - 1.0), p.max_w, p.gross - used)
                if w < 0.02:
                    break
                sh = w * eq / c
                cash -= sh * c * (1 + fee)
                used += w
                book[j] = _Pos(
                    j=j,
                    d0=t,
                    setup="ep" if is_ep[t, j] else "pb",
                    entry=c,
                    stop=lo,
                    stop0=lo,
                    shares=sh,
                    shares0=sh,
                    last=c,
                )
            held = sum(pos.shares * pos.last for pos in book.values())
            eq = cash + held
            equity[t] = eq

        for j, pos in book.items():
            wts[t, j] = pos.shares * pos.last / eq

    return {
        "weights": pd.DataFrame(wts, index=idx, columns=cols),
        "equity": pd.Series(equity, index=idx),
        "trades": pd.DataFrame(trades),
    }


def make_signal(p: Params) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        w: pd.DataFrame = simulate(bundle, p)["weights"]
        return w

    return signal


# --------------------------------------------------------------------------- diagnostics


def _stats(ret: pd.Series) -> dict[str, float]:
    r = ret.dropna()
    if r.std() == 0 or len(r) < 20:
        return {"sharpe": float("nan"), "cagr": float("nan"), "maxdd": float("nan")}
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    return {
        "sharpe": float(r.mean() / r.std() * np.sqrt(252)),
        "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1),
        "maxdd": float((eq / eq.cummax() - 1).min()),
        "vol": float(r.std() * np.sqrt(252)),
    }


def trade_summary(tr: pd.DataFrame) -> dict[str, Any]:
    if tr.empty:
        return {"n": 0}
    win = tr["R"] > 0
    out: dict[str, Any] = {
        "n": len(tr),
        "per_year": len(tr)
        / max(
            1.0,
            (pd.Timestamp(tr["exit_date"].max()) - pd.Timestamp(tr["entry_date"].min())).days
            / 365.25,
        ),
        "win_rate": float(win.mean()),
        "avg_win_pct": float(tr.loc[win, "ret"].mean()) if win.any() else float("nan"),
        "avg_loss_pct": float(tr.loc[~win, "ret"].mean()) if (~win).any() else float("nan"),
        "avg_R": float(tr["R"].mean()),
        "median_R": float(tr["R"].median()),
        "p90_R": float(tr["R"].quantile(0.9)),
        "max_R": float(tr["R"].max()),
        "share_R_from_top5pct": float(
            tr["R"].nlargest(max(1, len(tr) // 20)).sum() / tr.loc[win, "R"].sum()
        )
        if win.any()
        else float("nan"),
        "avg_stop_pct": float(tr["stop_pct"].mean()),
        "avg_days": float(tr["days"].mean()),
        "by_setup": tr.groupby("setup")["R"].agg(["size", "mean"]).round(3).to_dict(),
        "exit_mix": tr["why"].value_counts().to_dict(),
    }
    return out


VARIANTS: dict[str, Params] = {
    "base": Params(),
    "no_market_filter": Params(market_filter=False),
    "pullback_only": Params(ep=False),
    "ep_only": Params(pullback=False),
}


def main() -> None:
    from quant.experiment.gates import deflated_sharpe_gate
    from quant.experiment.harness import run_experiment
    from quant.experiment.ledger import LedgerRoot

    report: dict[str, Any] = {"family": FAMILY, "n_trials": N_TRIALS, "fee_bps": FEE_BPS}
    bundle = load_bundle()
    c = bundle["close"]
    print(f"panel {c.shape} {c.index.min().date()}..{c.index.max().date()}")
    spy = pd.read_parquet(CACHE / "etf_close.parquet")["SPY"].reindex(c.index).pct_change()
    report["spy"] = _stats(spy)

    def run_gated(name: str, p: Params, b: dict[str, pd.DataFrame]) -> dict[str, Any]:
        res = run_experiment(
            make_signal(p),
            b,
            family=FAMILY,
            lookback=63,
            holding=20,
            n_trials=N_TRIALS,
            ledger_root=LedgerRoot.canonical(),
            fee_bps=FEE_BPS,
            market="us.stock",
            exp_id=f"{FAMILY}__{name}",
        )
        gates = {g.name: f"{g.severity.value}: {g.message}" for g in res.gates}
        print(f"[{name}] verdict={res.verdict} oos_sharpe={res.sharpe:.2f}")
        for k, v in gates.items():
            print(f"    {k}: {v}")
        return {
            "verdict": res.verdict,
            "oos_sharpe": res.sharpe,
            "gates": gates,
            "exp_id": res.exp_id,
        }

    def full_sample(p: Params, b: dict[str, pd.DataFrame]) -> dict[str, Any]:
        sim = simulate(b, p)
        eq = sim["equity"]
        r = eq.pct_change().fillna(0.0)
        yearly = (1 + r).groupby(r.index.year).prod() - 1
        exposure = sim["weights"].sum(axis=1)
        return {
            "stats": _stats(r),
            "since_2020": _stats(r.loc["2020":]),
            "yearly": {int(k): round(float(v), 4) for k, v in yearly.items()},
            "avg_gross": float(exposure.mean()),
            "trades": trade_summary(sim["trades"]),
            "dsr_n_trials": {
                k: v
                for k, v in deflated_sharpe_gate(r.loc[r.ne(0).idxmax() :], N_TRIALS).detail.items()
                if k in ("sharpe", "prob")
            },
            "_sim": sim,
        }

    for name, p in VARIANTS.items():
        g = run_gated(name, p, bundle)
        fs = full_sample(p, bundle)
        sim = fs.pop("_sim")
        report[name] = {"gate": g, "full_sample": fs}
        print(json.dumps({k: v for k, v in fs.items() if k != "trades"}, default=str)[:900])
        print("   trades:", json.dumps(fs["trades"], default=str)[:900])
        if name == "base":
            sim["trades"].to_csv(CACHE / "base_trades.csv", index=False)
            tr = sim["trades"]
            t25 = tr[tr["entry_date"].str.startswith("2025")]
            report[name]["trades_2025"] = trade_summary(t25)

    # execution sensitivity: true stop orders (not gate-able in VectorEngine; same DSR stat)
    p_intra = replace(VARIANTS["base"], stop_mode="intraday")
    fs = full_sample(p_intra, bundle)
    fs.pop("_sim")
    report["base_intraday_stops"] = {"params": asdict(p_intra), "full_sample": fs}
    print("[base_intraday_stops]", json.dumps(fs, default=str)[:1500])

    # data sensitivity: re-admit the 205 names clean_panel dropped whole (volume-aware repair)
    rb = load_bundle(rescue=True)
    g = run_gated("base_rescue_panel", VARIANTS["base"], rb)
    fs = full_sample(VARIANTS["base"], rb)
    fs.pop("_sim")
    report["base_rescue_panel"] = {"gate": g, "full_sample": fs}
    print("[base_rescue_panel]", json.dumps(fs, default=str)[:1500])

    for fee in (10.0, 40.0):
        fs = full_sample(replace(VARIANTS["base"], fee_bps=fee), bundle)
        fs.pop("_sim")
        report[f"base_fee{int(fee)}"] = {"stats": fs["stats"], "since_2020": fs["since_2020"]}

    OUT.write_text(json.dumps(report, indent=1, default=str))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
