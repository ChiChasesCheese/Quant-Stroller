"""Pod AK -- CA-leg liquidity diagnostics on podAD's CONFIRMED DM4 month-end eq/bond book.

Pre-registration: ``README.md`` in this directory (committed before any real-data run).

0 alpha trials: podAC's weight panel, podAD's listings, cost (2.8 bp), capital ($500k) and engine
config are reused unchanged. Variants change only which TSX listing carries the CA legs (A: XIU +
duration-scaled XBB; A': XIU only) or when the fills happen (B: each target change split over two
sessions of the leg's own listing). A variant whose HELD book drifts from podAD's index targets
by more than 0.5 pp TE is stopped before any engine run (P0). Family ``pension_rebal`` stays at
k = 3; no ledger row.

Three modes (mirrors podAD: fornax builds the inputs, the engine runs on the repo-pinned
nautilus-trader locally)::

    # fornax: research panel + podAC weights + all listings -> exec_inputs/ (gitignored)
    FORNAX_DIR=workspace/zc/pods-run-podAK scripts/pod_fleet.sh run podAK_dm4_ca_liquidity
    # local, after rsyncing exec_inputs/ back
    uv run python research/pods/podAK_dm4_ca_liquidity/eval.py --gate
    # offline controls on the real gate path
    uv run python research/pods/podAK_dm4_ca_liquidity/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PODAD_DIR = HERE.parent / "podAD_pension_exec"

FAMILY = "pension_rebal"
N_TRIALS = 3  # inherited from podAC (#748) / podAD (#751); this pod charges 0
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed
MARKET = "us.stock"

# --- pre-registered (README) -- nothing below is swept ----------------------------------------
OOS_START, PANEL_END = "2011-05-10", "2026-07-02"  # podAC's scored window
B0_FULL_START = "2009-06-04"  # podAD's full start (ZCN first print); E1 pinned to it
FEE_BPS, FEE_2X_BPS = 2.8, 5.6
HEADLINE = "headline_usd_500k"
CAPITALS = {HEADLINE: 500_000.0, "diag_usd_100k": 100_000.0, "diag_usd_10m": 10_000_000.0}
LEVERAGE = 2.0
G1_MIN_GAP_SHRINK_BPS = 5.0
TE_TOL = 0.005  # 0.5 pp (P0 on the held book, G2 on the executed book)
PODAD_GATE = {"gap_bps": 200.0, "e3_sharpe": 0.304, "max_stale_share": 0.01}
BETA_WEEKS, BETA_MIN_WEEKS = 156, 104
PODAD_PUBLISHED = {"e2_gap_bps": -21.2, "e1_gap_bps": -24.3, "oos_e2e_sharpe": 0.657}

PODAD_LISTINGS: dict[str, tuple[str, str]] = {  # podAD CHOSEN (results_instrument_study.json)
    "US_EQ": ("US", "SPY"),
    "US_BOND": ("US", "IEF"),
    "UK_EQ": ("LSE", "ISF"),
    "UK_BOND": ("LSE", "IGLS"),
    "CA_EQ": ("TO", "ZCN"),
    "CA_BOND": ("TO", "XSB"),
    "DE_EQ": ("XETRA", "DBXD"),
    "DE_BOND": ("XETRA", "EXHC"),
}
XIU, XBB = ("TO", "XIU"), ("TO", "XBB")
LOCAL_CLOSES = (("TO", "XSB"), XBB)  # for the duration scale (local CAD returns)

#: variant -> (listing overrides, scale the CA_BOND column by s_m, 2-session split)
VARIANTS: dict[str, dict[str, Any]] = {
    "B0": {"override": {}, "scale_bond": False, "split": False},
    "A": {"override": {"CA_EQ": XIU, "CA_BOND": XBB}, "scale_bond": True, "split": False},
    "A_prime": {"override": {"CA_EQ": XIU}, "scale_bond": False, "split": False},
    "B": {"override": {}, "scale_bond": False, "split": True},
}
PODAC_FOLDS = (
    ("2011-05-10", "2014-05-19"),
    ("2014-05-20", "2017-05-30"),
    ("2017-05-31", "2020-06-10"),
    ("2020-06-11", "2023-06-20"),
    ("2023-06-21", "2026-07-02"),
)


def _load(name: str, path: Path) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _ad() -> Any:
    """podAD's eval module (its helpers are reused verbatim: carry, weights, research_net ...)."""
    return _load("podad_eval", PODAD_DIR / "eval.py")


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(pd.to_datetime(idx))
    return (d.tz_convert(None) if d.tz is not None else d).normalize()


def lname(lst: tuple[str, str]) -> str:
    return f"{lst[0]}/{lst[1]}"


def variant_listings(v: str) -> dict[str, tuple[str, str]]:
    return {**PODAD_LISTINGS, **VARIANTS[v]["override"]}


# ===================================================================================== dump ==
def dump() -> int:
    """fornax: podAC's research panel + weights (podAD's recipe) + every listing's USD bars."""
    from quant.data.quality import audit_bars

    ad = _ad()
    from instruments import Listing, load_listing, to_usd_bars  # podAD's (on sys.path via _ad)

    br = ad._breadth()
    INPUTS.mkdir(exist_ok=True)
    close, diag = br.build_panel(br.PRIMARY, "1996-03-01")
    w = br.pooled_weights(close, br.PRIMARY)
    oos = ad.research_net(close, w, FEE_BPS)
    receipt = ad._ann(oos[oos.index >= pd.Timestamp(OOS_START, tz="UTC")], 258)
    print(f"receipt: research OOS net Sharpe {receipt['sharpe']:.4f} vs podAC 0.7452")
    close.to_parquet(INPUTS / "research_close.parquet")
    w.to_parquet(INPUTS / "weights.parquet")
    listings = sorted({*PODAD_LISTINGS.values(), XIU, XBB})
    parts, local, info, audits = [], [], {}, {}
    for ex, code in listings:
        raw = load_listing(Listing(ex, code))
        usd, meta = to_usd_bars(raw, ex)
        name = lname((ex, code))
        info[name] = {**meta, "rows": len(usd), "first": str(usd["ts"].min().date())}
        win = usd[usd["ts"] >= pd.Timestamp("2009-01-01", tz="UTC")].reset_index(drop=True)
        rep = audit_bars(win[["ts", "open", "high", "low", "close", "volume"]])
        audits[name] = {
            "worst": rep.worst.value,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in rep.checks
                if c.severity.value != "ok"
            ],
        }
        parts.append(usd.assign(listing=name))
        if (ex, code) in LOCAL_CLOSES:
            local.append(raw[["ts", "close"]].assign(listing=name))
    pd.concat(parts, ignore_index=True).to_parquet(INPUTS / "bars.parquet")
    pd.concat(local, ignore_index=True).to_parquet(INPUTS / "local_close.parquet")
    meta_out = {
        "git": ad._git_head(),
        "panel": diag["panel"],
        "research_oos_receipt": receipt,
        "listings": info,
        "audit_bars": audits,
    }
    (INPUTS / "meta.json").write_text(json.dumps(meta_out, indent=2, default=str))
    print(
        json.dumps(
            {"listings": info, "audit_worst": {k: a["worst"] for k, a in audits.items()}},
            indent=1,
            default=str,
        )
    )
    print(f"dumped -> {INPUTS}")
    return 0


# ============================================================================ the variants ==
def _weekly_ret(level: pd.Series) -> pd.Series:
    s = level.copy()
    s.index = _naive(s.index)
    s = s[~s.index.duplicated(keep="last")].dropna()
    return s.resample("W-FRI").last().pct_change(fill_method=None)


def bond_scale(
    cmt_level: pd.Series, xsb_local: pd.Series, xbb_local: pd.Series, months: pd.PeriodIndex
) -> pd.DataFrame:
    """README "A: the XBB duration-scaling rule": per calendar month m, s_m = beta(XSB)/beta(XBB),
    each the OLS slope of the ETF's weekly local return on the CA 5y CMT TR weekly return, over
    the 156 complete W-FRI weeks ending on the last Friday strictly before m's first day."""
    df = pd.concat(
        {
            "cmt": _weekly_ret(cmt_level),
            "xsb": _weekly_ret(xsb_local),
            "xbb": _weekly_ret(xbb_local),
        },
        axis=1,
    ).dropna()
    rows = []
    for m in months:
        first = pd.Timestamp(m.start_time).normalize()
        prev = first - pd.Timedelta(days=1)
        cutoff = prev - pd.Timedelta(days=(prev.weekday() - 4) % 7)  # last Friday < first
        sub = df[df.index <= cutoff].tail(BETA_WEEKS)
        if len(sub) < BETA_MIN_WEEKS:
            rows.append({"month": str(m), "cutoff": cutoff, "n": len(sub), "s": np.nan})
            continue
        x = sub["cmt"].to_numpy()
        bx = float(np.cov(sub["xsb"].to_numpy(), x)[0, 1] / np.var(x, ddof=1))
        bb = float(np.cov(sub["xbb"].to_numpy(), x)[0, 1] / np.var(x, ddof=1))
        rows.append(
            {
                "month": str(m),
                "cutoff": cutoff,
                "n": len(sub),
                "beta_xsb": bx,
                "beta_xbb": bb,
                "s": bx / bb,
            }
        )
    return pd.DataFrame(rows).set_index("month")


def apply_bond_scale(wu: pd.DataFrame, s: pd.DataFrame, col: str = "CABOND") -> pd.DataFrame:
    out = wu.copy()
    sm = s["s"].reindex([str(p) for p in pd.DatetimeIndex(out.index).to_period("M")]).to_numpy()
    # rows with no s_m (fewer than 104 weeks of history) are left flat; the gate records how
    # many HELD rows that hits inside the measured span (0 on the real 2009+ data, README)
    out[col] = np.where(np.isnan(sm), 0.0, out[col].to_numpy() * np.nan_to_num(sm, nan=0.0))
    return out


def unscalable_held_rows(wu: pd.DataFrame, s: pd.DataFrame, start: str) -> int:
    sm = s["s"].reindex([str(p) for p in pd.DatetimeIndex(wu.index).to_period("M")]).to_numpy()
    held = (wu["CABOND"].to_numpy() != 0.0) & (wu.index >= pd.Timestamp(start))
    return int((held & np.isnan(sm)).sum())


def split_two_sessions(wu: pd.DataFrame, stale: dict[str, set[pd.Timestamp]]) -> pd.DataFrame:
    """README "B": on each leg's OWN print dates w'_t = (w_t + w_prev)/2 (flat before the first
    row), then carried onto the union -- so every target change trades half on its scheduled
    session and half on the listing's next session, and nothing trades on a carried bar."""
    out = pd.DataFrame(index=wu.index, columns=wu.columns, dtype=float)
    for c in wu.columns:
        printed = wu.index[~wu.index.isin(list(stale.get(str(c), set())))]
        ws = wu[c].reindex(printed)
        half = 0.5 * (ws + ws.shift(1, fill_value=0.0))
        out[c] = half.reindex(wu.index).ffill().fillna(0.0)
    return out


def build_variant(
    v: str,
    w: pd.DataFrame,
    bars_by_listing: dict[str, pd.DataFrame],
    s: pd.DataFrame | None,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], dict[str, set[pd.Timestamp]], pd.DatetimeIndex]:
    ad = _ad()
    legs = variant_listings(v)
    raw = {leg: bars_by_listing[lname(lst)] for leg, lst in legs.items()}
    bars, stale, union = ad.carry_onto_union(raw)
    wu = ad.weights_on(w, union)
    if VARIANTS[v]["scale_bond"]:
        assert s is not None
        unscaled = unscalable_held_rows(wu, s, max(B0_FULL_START, str(union.min().date())))
        if unscaled:
            print(f"  WARN {unscaled} held CA_BOND rows without s_m (left flat)")
        wu = apply_bond_scale(wu, s)
    if VARIANTS[v]["split"]:
        wu = split_two_sessions(wu, stale)
    return wu, bars, stale, union


# ============================================================================== measurement ==
def weekly_te(a: pd.Series, b: pd.Series) -> float:
    """Annualised (x sqrt 52) std of the weekly (W-FRI, compounded) return difference, on the
    weeks both series have at least one row."""

    def wk(r: pd.Series) -> pd.DataFrame:
        r = r.copy()
        r.index = _naive(r.index)
        g = (1.0 + r.fillna(0.0)).resample("W-FRI")
        return pd.DataFrame({"r": g.prod() - 1.0, "n": g.size()})

    wa, wb = wk(a), wk(b)
    j = wa.join(wb, lsuffix="_a", rsuffix="_b", how="inner")
    j = j[(j["n_a"] > 0) & (j["n_b"] > 0)]
    return float((j["r_a"] - j["r_b"]).std() * np.sqrt(52))


def daily_te(a: pd.Series, b: pd.Series, ppy: int) -> float:
    a, b = a.copy(), b.copy()
    a.index, b.index = _naive(a.index), _naive(b.index)
    j = pd.concat({"a": a, "b": b}, axis=1).dropna()
    return float((j["a"] - j["b"]).std() * np.sqrt(ppy))


def _slice(df: pd.DataFrame | pd.Series, start: str, end: str) -> Any:
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    return df[(df.index >= lo) & (df.index <= hi)]


def index_target(rc: pd.DataFrame, w: pd.DataFrame, start: str, end: str, fee: float) -> pd.Series:
    """podAD's "podAC research vector" row: podAC's weights on the index/CMT legs."""
    ad = _ad()
    rc = rc.copy()
    rc.index = _naive(rc.index)
    wr = w.copy()
    wr.index = _naive(wr.index)
    rc = _slice(rc, start, end)
    return ad.research_net(rc, wr.reindex(rc.index).fillna(0.0), fee)


def held_vector(
    wu: pd.DataFrame, bars: dict[str, pd.DataFrame], start: str, end: str, fee: float
) -> pd.Series:
    """The variant's held book on its own tradable bars (no execution) -- podAD's vector side."""
    from quant.backtest.book_engine import naive_panel
    from quant.experiment.book_e2e import trim_bars_to_span

    ad = _ad()
    ws = _slice(wu, start, end)
    close = naive_panel(trim_bars_to_span(bars, ws.index.min(), ws.index.max()), "close")
    return ad.research_net(close, ws, fee)


def run_engine(
    wu: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    stale: dict[str, set[pd.Timestamp]],
    start: str,
    end: str,
    *,
    capital: float,
    fee: float,
    target: pd.Series,
    leg_names: dict[str, str],
) -> tuple[dict[str, Any], pd.Series]:
    from quant.backtest.book_engine import BookNautilusEngine
    from quant.core.clock import realized_periods_per_year
    from quant.experiment.book_e2e import book_e2e_check

    ad = _ad()
    ws = _slice(wu, start, end)
    ppy = realized_periods_per_year(pd.DatetimeIndex(ws.index))
    t0 = time.time()
    res = book_e2e_check(
        ws,
        bars,
        market=MARKET,
        fee_bps=fee,
        starting_balance=capital,
        periods_per_year=ppy,
        engine=BookNautilusEngine(starting_balance=capital, commission_bps=fee, leverage=LEVERAGE),
    )
    secs = time.time() - t0
    book = res.book
    vec = held_vector(wu, bars, start, end, fee)
    e2e = book.equity.copy()
    e2e.index = _naive(e2e.index)
    e2e_r = e2e.pct_change(fill_method=None).dropna()
    sk = book.skipped
    reasons = sk["reason"].value_counts().to_dict() if len(sk) else {}
    fills = book.fills
    fdates = _naive(pd.Index(fills["ts"])) if len(fills) else pd.DatetimeIndex([])
    stale_fills = int(
        sum(d in stale.get(str(c), set()) for d, c in zip(fdates, fills["code"], strict=True))
    )
    from quant.backtest.book_engine import naive_panel
    from quant.experiment.book_e2e import trim_bars_to_span

    close = naive_panel(trim_bars_to_span(bars, ws.index.min(), ws.index.max()), "close")
    years = len(ws) / ppy
    fbl = ad.fills_by_leg(fills, close, float(e2e.mean()), years)
    out: dict[str, Any] = {
        "span": [str(t.date()) for t in res.span or ()],
        "periods_per_year": ppy,
        "capital_usd": capital,
        "fee_bps": fee,
        "vector_cagr": res.vector_cagr,
        "e2e_cagr": res.e2e_cagr,
        "gap_bps": res.gap_bps,
        "vector_tradable": ad._ann(vec, ppy),
        "e2e": ad._ann(e2e_r, ppy),
        "te_idx_weekly": weekly_te(e2e_r, target),
        "te_idx_daily": daily_te(e2e_r, target, ppy),
        "n_fills": len(fills),
        "denied_or_rejected": int(sum(reasons.get(r, 0) for r in ("denied", "rejected"))),
        "risk_denied": int(reasons.get("risk_denied", 0)),
        "lot_skips": int(reasons.get("lot", 0)),
        "skipped_by_reason": {str(k): int(v) for k, v in reasons.items()},
        "stale_fills": stale_fills,
        "stale_fill_share": stale_fills / max(len(fills), 1),
        "max_dd_e2e": float((e2e / e2e.cummax() - 1.0).min()),
        "fills_by_leg": {f"{k} ({leg_names.get(k, k)})": v for k, v in fbl.items()},
        "slippage_sum_bps": float(
            sum(v["slippage_vs_close_bps_of_book_per_year"] for v in fbl.values())
        ),
        "per_fold_sharpe_on_podac_folds": {
            f"{a}..{b}": {
                "e2e": ad._ann(_slice(e2e_r, a, b), ppy)["sharpe"],
                "vector_tradable": ad._ann(_slice(vec, a, b), ppy)["sharpe"],
            }
            for a, b in PODAC_FOLDS
            if pd.Timestamp(a) >= pd.Timestamp(start)
        },
        "seconds": round(secs, 1),
    }
    print(
        f"  [{start}..{end} ${capital:,.0f} fee {fee}] vec {res.vector_cagr:+.4f} e2e "
        f"{res.e2e_cagr:+.4f} gap {res.gap_bps:+.1f} | e2e SR {out['e2e']['sharpe']:.3f} "
        f"TEidx {out['te_idx_weekly']:.4f} slip {out['slippage_sum_bps']:.1f} fills {len(fills)}"
        f" skipped {out['skipped_by_reason']} stale {stale_fills} ({secs:.0f}s)",
        flush=True,
    )
    return out, e2e_r


# ===================================================================================== gate ==
def run_gate(
    w: pd.DataFrame,
    rc: pd.DataFrame,
    bars_by_listing: dict[str, pd.DataFrame],
    s: pd.DataFrame | None,
    audit_worst: dict[str, str],
    *,
    headline_only: bool = False,
    force: tuple[str, ...] = (),
) -> dict[str, Any]:
    """B0 first, then each variant: P0 held-book TE stop, then the engine grid, then G1-G3.

    ``force`` bypasses P0 -- used ONLY by the synthetic controls, never by ``--gate``."""
    tgt_oos = index_target(rc, w, OOS_START, PANEL_END, FEE_BPS)
    out: dict[str, Any] = {"variants": {}}
    b0_held_te: float | None = None
    b0_oos: dict[str, Any] | None = None
    b0_e2e_r: pd.Series | None = None
    for v in VARIANTS:
        if v in ("A", "A_prime") and s is None:
            continue
        print(f"== variant {v}", flush=True)
        legs = variant_listings(v)
        wu, bars, stale, union = build_variant(v, w, bars_by_listing, s)
        full_start = max(B0_FULL_START, str(union.min().date()))
        leg_names = {leg.replace("_", ""): lname(lst) for leg, lst in legs.items()}
        held_te = weekly_te(held_vector(wu, bars, OOS_START, PANEL_END, FEE_BPS), tgt_oos)
        rec: dict[str, Any] = {
            "listings": {k: lname(x) for k, x in legs.items()},
            "full_start": full_start,
            "p0_held_book_te_idx_weekly": held_te,
            "stale_bars_per_leg": {k: len(x) for k, x in stale.items()},
            "audit_worst": {lname(x): audit_worst.get(lname(x), "n/a") for x in legs.values()},
        }
        if VARIANTS[v]["scale_bond"]:
            assert s is not None
            rec["unscalable_held_ca_bond_rows_in_span"] = unscalable_held_rows(
                _ad().weights_on(w, union), s, full_start
            )
        if v == "B0":
            b0_held_te = held_te
        else:
            assert b0_held_te is not None
            rise = held_te - b0_held_te
            rec["p0_held_book_te_rise"] = rise
            rec["p0_stop"] = bool(rise > TE_TOL)
            print(f"  P0 held-book TE {held_te:.4f} vs B0 {b0_held_te:.4f} rise {rise:+.4f}")
            if rec["p0_stop"] and v not in force:
                rec["status"] = "STOPPED_P0"
                rec["note"] = (
                    "held book drifts from podAD's index targets by more than 0.5 pp TE: it would "
                    "be a charged arm, so it was not run through the engine (no Sharpe/CAGR)"
                )
                out["variants"][v] = rec
                continue
        runs: dict[str, Any] = {"full": {}, "oos": {}}
        e2e_oos_r = None
        for name, cap in CAPITALS.items():
            if headline_only and name != HEADLINE:
                continue
            for win, start in (("full", full_start), ("oos", OOS_START)):
                tgt = tgt_oos if win == "oos" else index_target(rc, w, start, PANEL_END, FEE_BPS)
                r, e2e_r = run_engine(
                    wu,
                    bars,
                    stale,
                    start,
                    PANEL_END,
                    capital=cap,
                    fee=FEE_BPS,
                    target=tgt,
                    leg_names=leg_names,
                )
                runs[win][name] = r
                if win == "oos" and name == HEADLINE:
                    e2e_oos_r = e2e_r
        if not headline_only:
            for win, start in (("full", full_start), ("oos", OOS_START)):
                tgt = index_target(rc, w, start, PANEL_END, FEE_2X_BPS)
                runs[win]["diag_headline_2x_cost"], _ = run_engine(
                    wu,
                    bars,
                    stale,
                    start,
                    PANEL_END,
                    capital=CAPITALS[HEADLINE],
                    fee=FEE_2X_BPS,
                    target=tgt,
                    leg_names=leg_names,
                )
        rec["runs"] = runs
        rec["status"] = "RAN"
        if v == "B0":
            b0_oos, b0_e2e_r = runs["oos"][HEADLINE], e2e_oos_r
        else:
            assert b0_oos is not None and b0_e2e_r is not None and e2e_oos_r is not None
            rec["te_e2e_vs_B0_e2e_weekly"] = weekly_te(e2e_oos_r, b0_e2e_r)
            rec["judgement"] = judge(rec, b0_oos)
        out["variants"][v] = rec
    out["adoption"] = adoption(out["variants"])
    return out


def judge(rec: dict[str, Any], b0: dict[str, Any]) -> dict[str, Any]:
    full, oos = rec["runs"]["full"][HEADLINE], rec["runs"]["oos"][HEADLINE]
    shrink = abs(b0["gap_bps"]) - abs(oos["gap_bps"])
    te_rise = oos["te_idx_weekly"] - b0["te_idx_weekly"]
    g3 = {
        "E1_full_abs_gap_le_200": abs(full["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E2_oos_abs_gap_le_200": abs(oos["gap_bps"]) <= PODAD_GATE["gap_bps"],
        "E3_oos_e2e_sr_ge_0.304": oos["e2e"]["sharpe"] >= PODAD_GATE["e3_sharpe"],
        "E4_no_denials": all(
            h["denied_or_rejected"] == 0 and h["risk_denied"] == 0 and h["lot_skips"] == 0
            for h in (full, oos)
        ),
        "V1_no_audit_fail": all(a != "fail" for a in rec["audit_worst"].values()),
        "V2_stale_le_1pct": max(full["stale_fill_share"], oos["stale_fill_share"])
        <= PODAD_GATE["max_stale_share"],
    }
    checks = {
        "G1_e2_gap_shrink_ge_5bps": shrink >= G1_MIN_GAP_SHRINK_BPS,
        "G2_te_idx_rise_le_0.5pp": te_rise <= TE_TOL,
        "G3_podAD_gate_holds": all(g3.values()),
    }
    return {
        "e2_gap_bps": oos["gap_bps"],
        "b0_e2_gap_bps": b0["gap_bps"],
        "e2_gap_shrink_bps": shrink,
        "te_idx_weekly": oos["te_idx_weekly"],
        "b0_te_idx_weekly": b0["te_idx_weekly"],
        "te_idx_rise": te_rise,
        "checks": checks,
        "g3_detail": g3,
        "passes": all(checks.values()),
    }


def adoption(vs: dict[str, Any]) -> dict[str, str]:
    """README "Order": A primary; A' only if A not adopted; B independent; never combined."""

    def ok(v: str) -> bool:
        return bool(vs.get(v, {}).get("judgement", {}).get("passes", False))

    def why(v: str) -> str:
        r = vs.get(v)
        if r is None:
            return "not run (inputs missing)"
        if r["status"] == "STOPPED_P0":
            return f"STOPPED at P0 (held-book TE rise {r['p0_held_book_te_rise'] * 100:+.2f} pp)"
        j = r["judgement"]
        failed = [k for k, x in j["checks"].items() if not x]
        return (
            f"{'ADOPT' if j['passes'] else 'NOT ADOPTED'} (E2 gap {j['b0_e2_gap_bps']:+.1f} -> "
            f"{j['e2_gap_bps']:+.1f}, shrink {j['e2_gap_shrink_bps']:+.1f} bps; TE_idx rise "
            f"{j['te_idx_rise'] * 100:+.2f} pp{'; failed ' + ', '.join(failed) if failed else ''})"
        )

    out = {"A": why("A"), "B": why("B")}
    out["A_prime"] = "not considered (A adopted)" if ok("A") else why("A_prime")
    return out


# ================================================================================ synthetic ==
def synthetic_world(*, thin_ca: bool) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """podAD's synthetic "same" world (podAC's planted ``rebal`` effect; each leg's research series
    is its own listing on its own market's sessions), plus synthetic XIU (= the CA_EQ series,
    deep) and XBB (2.5x the CA_BOND leg's return + noise, so the true s is ~0.4). ``thin_ca``
    gives ZCN/XSB a real bar range and a thin volume so a $125k leg walks the bar."""
    ad = _ad()
    close, w, bars = ad.synthetic_inputs(tradable="same")
    rng = np.random.default_rng(11)
    out = {lname(PODAD_LISTINGS[leg]): b.copy() for leg, b in bars.items()}
    out[lname(XIU)] = bars["CA_EQ"].copy()
    xb = bars["CA_BOND"].copy()
    r = pd.Series(xb["close"].to_numpy()).pct_change().fillna(0.0).to_numpy()
    px = 30.0 * np.cumprod(1.0 + 2.5 * r + rng.normal(0.0, 0.0005, len(r)))
    xb[["open", "high", "low", "close"]] = np.repeat(px[:, None], 4, axis=1)
    out[lname(XBB)] = xb
    if thin_ca:
        for lst in (PODAD_LISTINGS["CA_EQ"], PODAD_LISTINGS["CA_BOND"]):
            b = out[lname(lst)]
            c = b["close"].to_numpy()
            b["open"] = np.r_[c[0], c[:-1]]
            b["high"] = np.maximum(b["open"], c) * 1.004
            b["low"] = np.minimum(b["open"], c) * 0.996
            b["volume"] = 4_000.0
    return close, w, out


def split_mechanics(w: pd.DataFrame) -> dict[str, Any]:
    union = pd.DatetimeIndex(_naive(w.index).unique())
    wu = _ad().weights_on(w, union)
    ws = split_two_sessions(wu, {})
    d0, d1 = wu.diff().abs(), ws.diff().abs()
    return {
        "turnover_ratio_split_vs_orig": float(d1.sum().sum() / d0.sum().sum()),
        "max_trade_ratio_split_vs_orig": float(d1.max().max() / d0.max().max()),
        "n_trade_rows_orig": int((d0.sum(axis=1) > 0).sum()),
        "n_trade_rows_split": int((d1.sum(axis=1) > 0).sum()),
    }


def ca_slip(rec: dict[str, Any]) -> float:
    fbl = rec["runs"]["oos"][HEADLINE]["fills_by_leg"]
    return float(
        sum(
            v["slippage_vs_close_bps_of_book_per_year"]
            for k, v in fbl.items()
            if k.startswith("CA")
        )
    )


def s_summary(s: pd.DataFrame) -> dict[str, Any]:
    x = s["s"].dropna()
    q = x.quantile([0.05, 0.5, 0.95])
    return {
        "months": len(x),
        "median": float(q[0.5]),
        "p05": float(q[0.05]),
        "p95": float(q[0.95]),
        "min": float(x.min()),
        "max": float(x.max()),
        "median_beta_xsb": float(s["beta_xsb"].median()),
        "median_beta_xbb": float(s["beta_xbb"].median()),
    }


def months_of(w: pd.DataFrame) -> pd.PeriodIndex:
    return pd.period_range(_naive(w.index).min(), _naive(w.index).max(), freq="M")


def local_series(bars: dict[str, pd.DataFrame], lst: tuple[str, str]) -> pd.Series:
    b = bars[lname(lst)]
    return pd.Series(b["close"].to_numpy(dtype=float), index=_naive(pd.Index(b["ts"])))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--gate", action="store_true", help="local: run the engine on exec_inputs/")
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAK_dm4_ca_liquidity",
        "ticket": "qs-2ytu.23",
        "parent_pods": {"podAC": "#748 (research)", "podAD": "#751 (execution, confirmed)"},
        "family": FAMILY,
        "n_trials": N_TRIALS,
        "n_trials_new_this_pod": 0,
        "trial_accounting": "0-trial execution diagnostic on podAD's confirmed book: same weights, "
        "signal, cost, capital; listings/fill timing only; held-book drift > 0.5 pp TE is stopped "
        "at P0, never run; no ledger row",
        "pre_registration": "research/pods/podAK_dm4_ca_liquidity/README.md",
        "variants": {
            k: {
                "listings": {kk: lname(x) for kk, x in variant_listings(k).items()},
                **{kk: vv for kk, vv in VARIANTS[k].items() if kk != "override"},
            }
            for k in VARIANTS
        },
        "thresholds": {
            "G1_min_e2_gap_shrink_bps": G1_MIN_GAP_SHRINK_BPS,
            "P0_G2_max_te_idx_rise": TE_TOL,
            "G3_podAD_gate": PODAD_GATE,
        },
        "fee_bps": FEE_BPS,
        "market": MARKET,
    }
    if args.synthetic:
        controls: dict[str, Any] = {}
        close, w, bars = synthetic_world(thin_ca=False)
        s = bond_scale(
            close["CA_BOND"],
            local_series(bars, PODAD_LISTINGS["CA_BOND"]),
            local_series(bars, XBB),
            months_of(w),
        )
        ss = s_summary(s)
        controls["scale_recovery"] = {**ss, "ok": bool(abs(ss["median"] - 0.4) < 0.05)}
        sm = split_mechanics(w)
        controls["split_mechanics"] = {
            **sm,
            "ok": bool(
                abs(sm["turnover_ratio_split_vs_orig"] - 1.0) < 0.05
                and sm["max_trade_ratio_split_vs_orig"] <= 0.5 + 1e-9
            ),
        }
        print("== synthetic pipeline (deep bars; P0 enforced)", flush=True)
        pipe = run_gate(w, close, bars, s, {}, headline_only=True)
        controls["pipeline_deep"] = pipe
        print("== synthetic thin-CA control (P0 bypassed for B: controls only)", flush=True)
        close_t, w_t, bars_t = synthetic_world(thin_ca=True)
        thin = run_gate(w_t, close_t, bars_t, s, {}, headline_only=True, force=("B",))
        b0s, bs = ca_slip(thin["variants"]["B0"]), ca_slip(thin["variants"]["B"])
        ap_ = ca_slip(thin["variants"]["A_prime"])
        controls["thin_ca"] = {
            "ca_slippage_bps_B0": b0s,
            "ca_slippage_bps_B_split": bs,
            "ca_slippage_bps_A_prime_xiu": ap_,
            "b_split_p0_te_rise": thin["variants"]["B"]["p0_held_book_te_rise"],
            "ok": bool(b0s > 0.5 and bs < b0s and ap_ < b0s),
        }
        result["controls"] = controls
        result["controls_ok"] = all(
            c["ok"] for k, c in controls.items() if isinstance(c, dict) and "ok" in c
        )
        result["verdict"] = "SYNTHETIC (controls only -- not evidence)"
        out = HERE / "results_synthetic.json"
    elif args.gate:
        if not (INPUTS / "weights.parquet").exists():
            print(f"no inputs at {INPUTS}: run the fornax dump first (README Run)")
            return 1
        w = pd.read_parquet(INPUTS / "weights.parquet")
        rc = pd.read_parquet(INPUTS / "research_close.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        loc = pd.read_parquet(INPUTS / "local_close.parquet")
        meta = json.loads((INPUTS / "meta.json").read_text())
        bars = {
            str(c): g.drop(columns="listing").reset_index(drop=True)
            for c, g in long.groupby("listing")
        }
        lc = {
            str(c): pd.Series(g["close"].to_numpy(dtype=float), index=_naive(pd.Index(g["ts"])))
            for c, g in loc.groupby("listing")
        }
        s = bond_scale(
            rc["CA_BOND"], lc[lname(PODAD_LISTINGS["CA_BOND"])], lc[lname(XBB)], months_of(w)
        )
        audit_worst = {k: a["worst"] for k, a in meta["audit_bars"].items()}
        res = run_gate(w, rc, bars, s, audit_worst)
        b0 = res["variants"]["B0"]["runs"]
        result.update(
            {
                "inputs_meta": meta,
                "bond_scale_s_m": s_summary(s),
                "b0_rerun_vs_podAD_published": {
                    "published": PODAD_PUBLISHED,
                    "rerun": {
                        "e2_gap_bps": b0["oos"][HEADLINE]["gap_bps"],
                        "e1_gap_bps": b0["full"][HEADLINE]["gap_bps"],
                        "oos_e2e_sharpe": b0["oos"][HEADLINE]["e2e"]["sharpe"],
                    },
                },
                **res,
                "verdict": "; ".join(f"{k}: {v}" for k, v in res["adoption"].items()),
            }
        )
        print(json.dumps(res["adoption"], indent=2))
        out = HERE / "results_ca_liquidity.json"
    else:
        return dump()
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
