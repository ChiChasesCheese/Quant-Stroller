"""qs-m85d: 「根据利好买入是最确定的亏钱方式」— gap-up chasing, small-cap gap fades, earnings gaps.

Source: Douyin @寒叔聊投资 aweme 7697935247249296703 (ASR transcript distilled in
``research/rejected/good_news_gaps.md``). The overnight-vs-intraday claim is NOT re-run here: it
is ``research/rejected/overnight_anomaly.md`` (real, untradable at 5 bps/side) — cited only.

Predeclared claims → tests (all written before the first look at the data)
--------------------------------------------------------------------------
Universe: broad US common stock incl. delisted (``build`` = the qs-3sbv gated panel builder with
the ever-liquid bar at $2M/day; clean-dropped super-movers re-admitted by the volume-aware rescue,
because deleting them is outcome-correlated for a gap study). Tiers are PIT: eligible = prior
close >= $3 and 60d median raw $vol >= $1M (both known at the prior close); **large** = top 500 by
that $vol, **small** = rank > 1000. Entry at the gap-day OPEN; horizon h = trading days held,
exit at the close of day t+h-1. Excess = stock minus benchmark (SPY for large, IWM for small) over
the identical open→close window. Inference: the per-date mean of event excess (events on one
day are not independent), Newey-West t with lag h on that series.

* C2 large-tier gap-up >= 2%: 21/63d excess ~ 0, win rate ~45%; a holder from the prior close
  earns ~+3% over 21d (the gap itself).
* C3 earnings beat (EPS surprise > 10%) with a gap-up: 63d excess ~ +0.4pp, win rate ~49%.
* C4 gap-up >= 6%: small names ran ~+35% in the 15d before and fade from the open over 15d
  (~-10%); large names hold. Reported as the mean path C/C_{t-1} for k = -15..+15.
* C5 prior 15d run-up > 20% / > 30%: P(gap >= 6% within the next 5 days) 3x / 6x baseline; after
  such a gap-up, 21d return < half the unconditional, negative for > 30%.
* C6 earnings gap-down 3-6% / > 10%: 63d excess about -0.9pp / -2.5pp, win rate ~40%.
* C7 index: SPY gap-up > 1% (1993 →), 63d forward vs unconditional; 2009 and earlier vs after.

Earnings days come from ``us.calendar_earnings`` (``quant.data.shared_calendar``). Event day t:
BeforeMarket → the report date; AfterMarket → the next session; unknown → the first of those two
sessions whose gap clears the bucket threshold (causal: decided at each open).

Tradable (``run_experiment``, family ``good_news_gap_fade``, n_trials = 4): the engine prices
close-to-close, so sleeves enter at the CLOSE of the gap day.
  S1 short small-tier gap-ups >= 6% for 15d, S1b >= 10%; S2 short earnings gap-downs <= -10% for
  63d, S2b -6%..-3%. Each event -min(5%, 50%/N_active) of equity, hedged dollar-for-dollar with the
  tier's ETF; 30 bps per side (spread + short borrow on small caps), 60 bps sensitivity.

Usage (fornax)::

    python research/good_news_gaps_e2e.py study      # event study → JSON
    python research/good_news_gaps_e2e.py trade      # run_experiment sleeves (ledger)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".baseline_cache" / "qs-m85d"
OUT = Path(__file__).resolve().parent / "good_news_gaps_results.json"
FAMILY = "good_news_gap_fade"
N_TRIALS = 4
LARGE_N, SMALL_FROM = 500, 1000


# --------------------------------------------------------------------------- data


def load(*, rescue: bool = True) -> dict[str, pd.DataFrame]:
    """Gated panels on the SPY calendar. ``rescue`` re-admits the names clean_panel dropped whole
    (event study: deleting super-movers is outcome-correlated); the tradable sleeves use the
    canonical gated panel only (``run_experiment``'s data_quality gate)."""
    from quant.data.raw import raw_ohlcv_panels

    etf = raw_ohlcv_panels("US", ["SPY", "IWM", "QQQ"])
    cal = etf["close"]["SPY"].dropna().index
    p: dict[str, pd.DataFrame] = {}
    for f in ("open", "high", "low", "close", "volume"):
        a = pd.read_parquet(CACHE / f"{f}.parquet")
        if rescue:
            a = pd.concat([a, pd.read_parquet(CACHE / f"rescue_{f}.parquet")], axis=1)
        p[f] = a.astype("float64").reindex(cal)
    dv = pd.read_parquet(CACHE / "dollar_volume.parquet").astype("float64")
    p["dv"] = dv.reindex(index=cal, columns=p["close"].columns)
    live = p["close"].columns[p["close"].notna().any().to_numpy()]
    p = {k: v[live] for k, v in p.items()}
    for f in ("open", "close"):
        p[f"etf_{f}"] = etf[f][["SPY", "IWM", "QQQ"]].reindex(cal).astype("float64")
    return p


def tiers(p: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(large, small, eligible) boolean panels, PIT: from data up to the prior close.

    Eligibility also requires a coherent gap: the gap-day open and the prior close inside their
    own bars' [low, high] (0.5% tolerance) and |gap| <= 100% — a mis-scaled open or close (the
    open/close basis defect class) otherwise manufactures phantom gaps. Known at the open of t
    except the gap-day high/low, which only screens data integrity, never the signal."""
    c, o, h, lo = p["close"], p["open"], p["high"], p["low"]
    dv60 = p["dv"].rolling(60, min_periods=40).median().shift(1)
    tol = 0.005
    coherent = (
        (o >= lo * (1 - tol))
        & (o <= h * (1 + tol))
        & (c.shift(1) >= lo.shift(1) * (1 - tol))
        & (c.shift(1) <= h.shift(1) * (1 + tol))
        & ((o / c.shift(1) - 1.0).abs() <= 1.0)
    )
    elig = (c.shift(1) >= 3.0) & (dv60 >= 1e6) & coherent
    rank = dv60.where(elig).rank(axis=1, ascending=False)
    return rank <= LARGE_N, rank > SMALL_FROM, elig


def fwd_excess(
    p: dict[str, pd.DataFrame], h: int, bench: str, *, from_prior_close: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(stock, stock - bench) return from the open of t (or close of t-1) to the close of t+h-1."""
    c = p["close"]
    exit_ = c.shift(-(h - 1))
    entry = c.shift(1) if from_prior_close else p["open"]
    stock = exit_ / entry - 1.0
    bc, bo = p["etf_close"][bench], p["etf_open"][bench]
    b_entry = bc.shift(1) if from_prior_close else bo
    b = bc.shift(-(h - 1)) / b_entry - 1.0
    return stock, stock.sub(b, axis=0)


def summarize(mask: pd.DataFrame, x: pd.DataFrame, h: int) -> dict[str, Any]:
    """Event stats on returns winsorized at the event set's 1st/99th percentiles (a broad
    small-cap panel carries residual mis-adjusted prints whose raw means are meaningless),
    plus the raw median and a Newey-West t (lag h) on the per-date winsorized mean."""
    v = x.where(mask & np.isfinite(x))
    flat = v.stack().dropna()
    if flat.empty:
        return {"n": 0}
    lo_q, hi_q = flat.quantile(0.01), flat.quantile(0.99)
    w = v.clip(lower=lo_q, upper=hi_q)
    wflat = flat.clip(lower=lo_q, upper=hi_q)
    daily = w.mean(axis=1).dropna()
    y = daily.to_numpy()
    n = len(y)
    mu = float(y.mean())
    e = y - mu
    lag = min(h, n - 1)
    s = float(e @ e) / n
    for k in range(1, lag + 1):
        s += 2 * (1 - k / (lag + 1)) * float(e[k:] @ e[:-k]) / n
    t = mu / np.sqrt(s / n) if s > 0 else float("nan")
    return {
        "n": int(flat.size),
        "dates": int(n),
        "wmean": float(wflat.mean()),
        "median": float(flat.median()),
        "win": float((flat > 0).mean()),
        "date_wmean": mu,
        "nw_t": float(t),
    }


# --------------------------------------------------------------------------- study


def event_sessions(i0: int, on_session: bool, timing: object) -> list[int]:
    """Candidate sessions whose open can first reflect a report (causal; see module doc).

    ``i0`` = first session >= the report date; ``on_session`` = the report date is a session.
    BeforeMarket → i0; AfterMarket → the next session after the report date; unknown → both."""
    after = i0 + 1 if on_session else i0
    if timing == "BeforeMarket":
        return [i0]
    if timing == "AfterMarket":
        return [after]
    return [i0, after] if after != i0 else [i0]


def earnings_events(p: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Earnings rows on the panel's names with ``i0`` / ``on_session`` for :func:`event_sessions`."""
    from quant.data.shared_calendar import shared_earnings_calendar

    cal = shared_earnings_calendar(country="US")
    cols = set(p["close"].columns)
    cal = cal[cal["code"].isin(cols)]
    days = p["close"].index
    rd = pd.DatetimeIndex(pd.to_datetime(cal["report_date"])).tz_localize("UTC")
    d0 = days.searchsorted(rd)
    on = np.zeros(len(d0), dtype=bool)
    ok = d0 < len(days)
    on[ok] = days[d0[ok]] == rd[ok]
    out = cal.assign(i0=d0, on_session=on)
    # keep reports dated on the window's last session (their candidate sessions past the end are
    # dropped by the callers' bounds check) — dropping them made a truncated window disagree with
    # the full run at its final bar, which the truncation gate correctly flagged as look-ahead
    out = out[(out["i0"] > 0) & (out["i0"] < len(days))]
    return out.reset_index(drop=True)


def study() -> dict[str, Any]:
    p = load()
    large, small, elig = tiers(p)
    c, o = p["close"], p["open"]
    gap = o / c.shift(1) - 1.0
    run15 = c.shift(1) / c.shift(16) - 1.0
    res: dict[str, Any] = {
        "panel": [str(c.index.min().date()), str(c.index.max().date()), int(c.shape[1])],
        "tier_sizes": {
            "large_avg": float(large.sum(axis=1).mean()),
            "small_avg": float(small.sum(axis=1).mean()),
        },
    }
    post = pd.Series(c.index.year >= 2010, index=c.index)

    def on_post(m: pd.DataFrame) -> pd.DataFrame:
        return m.mul(post, axis=0).astype(bool)

    # C2 — large-tier gap-up >= 2% since 2010: chase at the open vs hold from the prior close
    m2 = on_post(large & (gap >= 0.02))
    c2: dict[str, Any] = {}
    for h in (21, 63):
        _, ex = fwd_excess(p, h, "SPY")
        _, hx = fwd_excess(p, h, "SPY", from_prior_close=True)
        c2[f"chase_{h}d"] = summarize(m2, ex, h)
        c2[f"holder_{h}d"] = summarize(m2, hx, h)
    res["C2_large_gap2_chase"] = c2

    # C4 — gap-up >= 6% path by tier (C_{t+k}/C_{t-1}, k = -15..+15, and the gap open)
    for name, tier, bench in (("large", large, "SPY"), ("small", small, "IWM")):
        m = tier & (gap >= 0.06)
        base = c.shift(1)
        path = {}
        for k in range(-15, 16):
            rel = (
                c.shift(-k) / base
                if k != -1
                else pd.DataFrame(1.0, index=c.index, columns=c.columns)
            )
            path[k] = float(rel.where(m).stack().dropna().median() * 100)
        path["open"] = float((o / base).where(m).stack().dropna().median() * 100)
        _, ex15 = fwd_excess(p, 15, bench)
        raw15, _ = fwd_excess(p, 15, bench)
        res[f"C4_{name}_gap6"] = {
            "path_vs_prior_close": path,
            "chase_15d_excess": summarize(m, ex15, 15),
            "chase_15d_raw": summarize(m, raw15, 15),
        }

    # C5 — run-up then gap
    base_gap = (gap >= 0.06) & (large | small)
    nxt = base_gap.astype(float).shift(-1).rolling(5, min_periods=1).max().shift(-4) > 0
    univ = (large | small) & run15.notna() & elig
    c5: dict[str, Any] = {"p_gap6_next5d": {}}
    for lo_, hi_ in ((None, 0.2), (0.2, 0.3), (0.3, None)):
        sel = (
            univ
            & ((run15 > lo_) if lo_ is not None else True)
            & ((run15 <= hi_) if hi_ is not None else True)
        )
        key = f"run15_{lo_}_{hi_}"
        c5["p_gap6_next5d"][key] = float(nxt.where(sel).stack().dropna().mean())
    raw21, _ = fwd_excess(p, 21, "IWM")
    gu = (large | small) & (gap >= 0.06)
    for lo_ in (None, 0.2, 0.3):
        sel = gu & ((run15 > lo_) if lo_ is not None else True)
        c5[f"after_gap6_run>{lo_}_21d_raw"] = summarize(sel, raw21, 21)
    c5["unconditional_21d_raw"] = summarize(univ, raw21, 21)
    res["C5_runup_then_gap"] = c5

    # C3 / C6 — earnings
    ev = earnings_events(p)
    days = c.index
    col = {k: i for i, k in enumerate(c.columns)}
    gap_a = gap.to_numpy()
    _, ex63 = fwd_excess(p, 63, "SPY")
    ex_a = ex63.to_numpy()
    rows = []
    for r in ev.itertuples(index=False):
        j = col[r.code]
        rows.append((event_sessions(r.i0, r.on_session, r.timing), j, r.surprise))
    buckets = {"beat10_gapup": [], "gapdown_3_6": [], "gapdown_10": []}
    for cand, j, sur in rows:
        for b, cond in (
            (
                "beat10_gapup",
                lambda g, s=sur: s is not None and np.isfinite(s) and s > 10 and g > 0,
            ),
            ("gapdown_3_6", lambda g: -0.06 <= g <= -0.03),
            ("gapdown_10", lambda g: g < -0.10),
        ):
            for i in cand:  # causal: the first session whose open clears the bucket rule
                if i < len(days) and np.isfinite(gap_a[i, j]) and cond(gap_a[i, j]):
                    if np.isfinite(ex_a[i, j]):
                        buckets[b].append((i, j, float(ex_a[i, j])))
                    break
    c36: dict[str, Any] = {}
    for b, lst in buckets.items():
        if not lst:
            c36[b] = {"n": 0}
            continue
        m = np.zeros(c.shape, dtype=bool)
        for i, j, _ in lst:
            m[i, j] = True
        em = pd.DataFrame(m, index=days, columns=c.columns) & elig
        c36[b] = summarize(em, ex63, 63)
    res["C3_C6_earnings_63d_excess_vs_SPY"] = c36

    # C7 — SPY gaps since 1993 (raw history)
    from quant.data.raw import raw_bars

    spy = raw_bars("US", "SPY").set_index("ts")
    sg = spy["open"] / spy["close"].shift(1) - 1
    f63 = spy["close"].shift(-62) / spy["open"] - 1
    c7 = {}
    for lab, sl in (("<=2009", slice(None, "2009-12-31")), (">=2010", slice("2010-01-01", None))):
        g, f = sg.loc[sl], f63.loc[sl]
        for thr in (0.01, 0.02):
            ev7 = f[g > thr].dropna()
            c7[f"{lab}_gap>{thr}"] = {
                "n": len(ev7),
                "mean63": float(ev7.mean()),
                "uncond63": float(f.dropna().mean()),
            }
    res["C7_spy_gaps"] = c7
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str)[:6000])
    return res


# --------------------------------------------------------------------------- tradable


def _short_sleeve(
    p: dict[str, pd.DataFrame], events: pd.DataFrame, hold: int, etf: str
) -> pd.DataFrame:
    """Weights at the close of day t: short every event entered at t-0..t-hold+1, ETF hedge."""
    active = events.astype(float).rolling(hold, min_periods=1).sum().clip(upper=1.0)
    n = active.sum(axis=1)
    w_each = (0.5 / n.where(n > 0)).clip(upper=0.05).fillna(0.0)
    w = -active.mul(w_each, axis=0)
    w[etf] = -w.sum(axis=1)
    return w


_TRADE_CTX: dict[str, Any] = {}

SLEEVES = (
    ("S1_short_small_gap6_15d", "small_gapup", 0.06, 15, "IWM"),
    ("S1b_short_small_gap10_15d", "small_gapup", 0.10, 15, "IWM"),
    ("S2_short_earn_gapdown10_63d", "earn_gapdown", -0.10, 63, "SPY"),
    ("S2b_short_earn_gapdown3_6_63d", "earn_gapdown", -0.06, 63, "SPY"),
)
FEES = (30.0, 60.0)


def _earnings_mask(q: dict[str, pd.DataFrame], gap: pd.DataFrame, thr: float) -> pd.DataFrame:
    ev = earnings_events(q)
    m = pd.DataFrame(False, index=q["close"].index, columns=q["close"].columns)
    col = {k: i for i, k in enumerate(m.columns)}
    g = gap.to_numpy()
    arr = m.to_numpy()
    lo_, hi_ = (-1.0, -0.10) if thr == -0.10 else (-0.06, -0.03)
    for r in ev.itertuples(index=False):
        j = col[r.code]
        for i in event_sessions(r.i0, r.on_session, r.timing):
            if i < len(m) and np.isfinite(g[i, j]) and lo_ <= g[i, j] <= hi_:
                arr[i, j] = True
                break
    return pd.DataFrame(arr, index=m.index, columns=m.columns)


def _make_signal(kind: str, thr: float, hold: int, etf: str) -> Any:
    def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        cl = b["close"]
        p = _TRADE_CTX["p"]
        q = {k: v.loc[: cl.index[-1]] for k, v in p.items()}  # everything recomputed on the window
        _, sm, el = tiers(q)
        gap = q["open"] / q["close"].shift(1) - 1.0
        ev = sm & (gap >= thr) if kind == "small_gapup" else _earnings_mask(q, gap, thr) & el
        w = _short_sleeve(q, ev.fillna(False), hold, etf)
        return w.reindex(index=cl.index, columns=cl.columns).fillna(0.0)

    return signal


def _precompute(k: int) -> Any:
    from quant.experiment.harness import precompute_experiment

    (name, kind, thr, hold, etf), fee = _TRADE_CTX["jobs"][k]
    return precompute_experiment(
        _make_signal(kind, thr, hold, etf),
        _TRADE_CTX["bundle"],
        family=FAMILY,
        lookback=63,
        holding=hold,
        n_trials=N_TRIALS,
        fee_bps=fee,
        market="us.stock",
        exp_id=f"{FAMILY}__{name}__fee{int(fee)}",
    )


def trade(only: str | None = None) -> None:
    """Stage A in forked workers (data loaded once, shared copy-on-write), stage B serially in
    declared order — the qs-u201 contract, so the family's DSR charge is never under-read."""
    import multiprocessing as mp

    from quant.experiment.harness import finish_experiment
    from quant.experiment.ledger import LedgerRoot

    p = load(rescue=False)
    _TRADE_CTX["p"] = p
    _TRADE_CTX["bundle"] = {
        "close": pd.concat([p["close"], p["etf_close"][["SPY", "IWM"]]], axis=1)
    }
    _TRADE_CTX["jobs"] = [
        (sl, fee) for sl in SLEEVES for fee in FEES if only is None or sl[0].startswith(only)
    ]
    with mp.get_context("fork").Pool(len(_TRADE_CTX["jobs"])) as pool:
        pres = pool.map(_precompute, range(len(_TRADE_CTX["jobs"])))
    report: dict[str, Any] = {}
    for ((name, *_), fee), pre in zip(_TRADE_CTX["jobs"], pres, strict=True):
        res = finish_experiment(
            pre, ledger_root=LedgerRoot.canonical(), source_script="research/good_news_gaps_e2e.py"
        )
        gates = {g.name: f"{g.severity.value}: {g.message}" for g in res.gates}
        report[f"{name}__fee{int(fee)}"] = {
            "verdict": res.verdict,
            "oos_sharpe": res.sharpe,
            "gates": gates,
        }
        print(name, fee, res.verdict, round(res.sharpe, 3), flush=True)
        for k, v in gates.items():
            print("   ", k, v, flush=True)
    path = OUT.parent / "good_news_gaps_trade.json"
    merged = json.loads(path.read_text()) if path.exists() else {}
    merged.update(report)
    path.write_text(json.dumps(merged, indent=1, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["study", "trade"])
    ap.add_argument("--only", default=None, help="trade: run sleeves whose name starts with this")
    a = ap.parse_args()
    study() if a.cmd == "study" else trade(a.only)


if __name__ == "__main__":
    main()
