"""Pod AD -- execution gate for podAC's EXISTING pooled DM4 month-end equity/bond book.

Pre-registration: ``README.md`` in this directory (committed before any real-data run). The
instrument study (``instrument_study.py`` -> ``results_instrument_study.json``) ran first and
looked at prices only.

No new alpha trial: podAC's weight panel (``breadth.pooled_weights(close, PRIMARY)`` on podAC's
own research panel) is imported, never re-fit, and run whole through ``BookNautilusEngine`` via
``quant.experiment.book_e2e.book_e2e_check`` on the tradable listings chosen by the study, all in
USD on one ``us.stock`` account. Family ``pension_rebal`` stays at k = 3. No ledger row.

Three modes (mirrors podX: fornax builds the inputs, the engine runs on the repo-pinned
nautilus-trader locally)::

    # fornax: research panel + podAC weights + chosen listings -> exec_inputs/ (gitignored)
    FORNAX_DIR=workspace/zc/pods-run-podAD scripts/pod_fleet.sh run podAD_pension_exec
    # local, after rsyncing exec_inputs/ back
    uv run python research/pods/podAD_pension_exec/eval.py --gate
    # offline controls on the real gate path
    uv run python research/pods/podAD_pension_exec/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from instruments import LEGS, VENUE_CCY, Listing, load_listing, to_usd_bars  # noqa: E402

FAMILY = "pension_rebal"
N_TRIALS = 3  # inherited from podAC (#748); this pod charges 0 (execution measurement)
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed
MARKET = "us.stock"  # every leg is a USD-priced line on one us.stock account (README)

# --- pre-registered (README "Pre-registration") -- nothing below is swept --------------------
CHOSEN: dict[str, tuple[str, str]] = {  # = results_instrument_study.json "chosen"
    "US_EQ": ("US", "SPY"),
    "US_BOND": ("US", "IEF"),
    "UK_EQ": ("LSE", "ISF"),
    "UK_BOND": ("LSE", "IGLS"),
    "CA_EQ": ("TO", "ZCN"),
    "CA_BOND": ("TO", "XSB"),
    "DE_EQ": ("XETRA", "DBXD"),
    "DE_BOND": ("XETRA", "EXHC"),
}
OOS_START, PANEL_END = "2011-05-10", "2026-07-02"  # podAC's scored window
FEE_BPS = 2.8  # podAC's research cost basis (us.stock central), one-way per leg, BOTH paths
FEE_2X_BPS = 5.6
HEADLINE = "headline_usd_500k"
CAPITALS = {HEADLINE: 500_000.0, "diag_usd_100k": 100_000.0, "diag_usd_10m": 10_000_000.0}
LEVERAGE = 2.0  # BookNautilusEngine default = Reg-T 50% initial margin; the book's gross is 2.0
WARN_GAP_BPS = 200.0  # E1/E2 = podX / book_e2e_check default, unchanged
E3_SHARPE_FLOOR = 0.304  # podAC's admission floor (its P4 bar)
MAX_STALE_FILL_SHARE = 0.01
RESEARCH_OOS_SHARPE = 0.7452  # podAC results_dm4_pooled.json oos_ann.sharpe (receipt target)
PODAC_FOLDS = (  # podAC results_dm4_pooled.json "folds" (report-only per-fold split)
    ("2011-05-10", "2014-05-19"),
    ("2014-05-20", "2017-05-30"),
    ("2017-05-31", "2020-06-10"),
    ("2020-06-11", "2023-06-20"),
    ("2023-06-21", "2026-07-02"),
)


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _breadth() -> Any:
    return _load("podac_breadth", HERE.parent / "podAC_pension_breadth" / "breadth.py")


def _git_head() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE
    ).stdout.strip()


def engine_code(leg: str) -> str:
    """Engine instrument code for a leg: Nautilus reads ``_`` in a symbol as a spread separator,
    so ``US_EQ`` -> ``USEQ`` (weights and bars are renamed together; nothing else changes)."""
    return leg.replace("_", "")


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(pd.to_datetime(idx))
    return (d.tz_convert(None) if d.tz is not None else d).normalize()


def research_net(close: pd.DataFrame, w: pd.DataFrame, fee_bps: float) -> pd.Series:
    """The research-convention book return (``vector_book_cagr``'s own formula): positions at t
    were decided at t-1, per-side fee on traded weight."""
    ret = close.pct_change(fill_method=None).fillna(0.0)
    w = w.reindex(index=close.index).fillna(0.0)
    traded = (w - w.shift(1, fill_value=0.0)).abs()
    return (w.shift(1, fill_value=0.0) * ret).sum(axis=1) - traded.sum(axis=1) * fee_bps / 1e4


def _ann(r: pd.Series, ppy: int) -> dict[str, float]:
    from quant.backtest.metrics import compute_metrics

    r = r.dropna()
    m = compute_metrics((1.0 + r).cumprod(), periods_per_year=ppy)
    return {
        "sharpe": float(m.sharpe),
        "cagr": float(m.cagr),
        "ann_vol": float(r.std() * np.sqrt(ppy)),
        "years": len(r) / ppy,
    }


# ===================================================================================== dump ==
def dump() -> int:
    """fornax: podAC's research panel + weights (unchanged) + the chosen listings' USD bars."""
    from quant.data.quality import audit_bars

    br = _breadth()
    INPUTS.mkdir(exist_ok=True)
    close, diag = br.build_panel(br.PRIMARY, "1996-03-01")  # podAC's START, the same panel
    w = br.pooled_weights(close, br.PRIMARY)
    ppy = 258  # podAC's realised union rate
    oos = research_net(close, w, FEE_BPS)
    oos = oos[oos.index >= pd.Timestamp(OOS_START, tz="UTC")]
    receipt = _ann(oos, ppy)
    print(
        f"receipt: research OOS net Sharpe {receipt['sharpe']:.4f} vs podAC {RESEARCH_OOS_SHARPE}"
    )
    close.to_parquet(INPUTS / "research_close.parquet")
    w.to_parquet(INPUTS / "weights.parquet")
    parts, info, audits = [], {}, {}
    for leg in LEGS:
        ex, code = CHOSEN[leg]
        raw = load_listing(Listing(ex, code))
        usd, meta = to_usd_bars(raw, ex)
        info[leg] = {"listing": f"{ex}/{code}", **meta, "rows": len(usd)}
        win = usd[usd["ts"] >= pd.Timestamp("2009-01-01", tz="UTC")].reset_index(drop=True)
        rep = audit_bars(win[["ts", "open", "high", "low", "close", "volume"]])
        audits[leg] = {
            "worst": rep.worst.value,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in rep.checks
                if c.severity.value != "ok"
            ],
        }
        parts.append(usd.assign(code=leg))
    pd.concat(parts, ignore_index=True).to_parquet(INPUTS / "bars.parquet")
    meta_out = {
        "git": _git_head(),
        "panel": diag["panel"],
        "research_oos_receipt": receipt,
        "instruments": info,
        "audit_bars": audits,
        "fx": {v: s for v, (_, s) in VENUE_CCY.items()},
    }
    (INPUTS / "meta.json").write_text(json.dumps(meta_out, indent=2, default=str))
    print(json.dumps(meta_out["instruments"], indent=1, default=str))
    print(f"dumped -> {INPUTS}")
    return 0


# ================================================================================ preparing ==
def carry_onto_union(
    bars: dict[str, pd.DataFrame],
) -> tuple[dict[str, pd.DataFrame], dict[str, set[pd.Timestamp]], pd.DatetimeIndex]:
    """Every leg's bars on the union of all legs' print dates (from the latest first print).

    A leg with no print on a union date gets a CARRIED bar (OHLC = last close, volume 0): it
    books 0 that day on both paths, as podAC's union panel does. Without it the vector side's
    ``pct_change(fill_method=None)`` would drop the whole return across another venue's
    holiday. Carried (code, date) pairs are returned so a fill on one can be counted (it would
    be a fill at a stale price on a closed venue -- validity check V2)."""
    lo = max(_naive(pd.Index(b["ts"])).min() for b in bars.values())
    union = pd.DatetimeIndex(
        sorted(set().union(*[set(_naive(pd.Index(b["ts"]))) for b in bars.values()]))
    )
    union = union[union >= lo]
    out: dict[str, pd.DataFrame] = {}
    stale: dict[str, set[pd.Timestamp]] = {}
    for code, b in bars.items():
        f = b.copy()
        f.index = _naive(pd.Index(f["ts"]))
        f = f[~f.index.duplicated(keep="last")].drop(columns="ts")
        g = f.reindex(union)
        miss = g["close"].isna()
        g["close"] = g["close"].ffill()
        for col in ("open", "high", "low"):
            g[col] = g[col].where(~miss, g["close"])
        g["volume"] = g["volume"].where(~miss, 0.0).fillna(0.0)
        g = g.dropna(subset=["close"])
        stale[engine_code(code)] = set(g.index[miss.reindex(g.index).to_numpy()])
        g.index = g.index.tz_localize("UTC")
        out[engine_code(code)] = g.rename_axis("ts").reset_index()[
            ["ts", "open", "high", "low", "close", "volume"]
        ]
    return out, stale, union


def weights_on(w: pd.DataFrame, union: pd.DatetimeIndex) -> pd.DataFrame:
    """podAC's weights (levels, ffilled per market) carried onto the tradable union index."""
    ww = w.copy()
    ww.index = _naive(ww.index)
    ww = ww[~ww.index.duplicated(keep="last")]
    out = ww.reindex(ww.index.union(union)).ffill().reindex(union).fillna(0.0)
    return out[list(LEGS)].rename(columns=engine_code)


# ============================================================================== measurement ==
def fills_by_leg(
    fills: pd.DataFrame, close: pd.DataFrame, mean_nav: float, years: float
) -> dict[str, Any]:
    """Report-only, added after run 1 to explain the gap (README "Results"): per leg, the fill
    count, days with more than one fill, and the fill-price slippage against that day's close,
    signed so that a cost is positive, as bps of the book per year
    ``sum(sign * (px - close) * |qty|) / mean NAV / years``. Nautilus fills a bar-driven market
    order against the bar split into O/H/L/C levels (volume/4 each), so an order larger than a
    quarter of the bar's volume walks off the close -- a bar-volume liquidity cost."""
    if not len(fills):
        return {}
    f = fills.assign(d=_naive(pd.Index(fills["ts"])))
    out: dict[str, Any] = {}
    for code, g in f.groupby("code"):
        c = close[str(code)].reindex(pd.DatetimeIndex(g["d"])).to_numpy(dtype=float)
        sgn = np.sign(g["qty"].to_numpy(dtype=float))
        px = g["px"].to_numpy(dtype=float)
        cost_usd = float(np.nansum(sgn * (px - c) * g["qty"].abs().to_numpy(dtype=float)))
        per_day = g.groupby("d").size()
        out[str(code)] = {
            "fills": len(g),
            "days_with_split_fill": int((per_day > 1).sum()),
            "turnover_x_nav_per_year": float(
                (g["qty"].abs() * g["px"]).sum() / mean_nav / max(years, 1e-9)
            ),
            "slippage_vs_close_bps_of_book_per_year": cost_usd / mean_nav / max(years, 1e-9) * 1e4,
        }
    return out


def measure(
    w: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    stale: dict[str, set[pd.Timestamp]],
    research_close: pd.DataFrame | None,
    w_research: pd.DataFrame | None,
    start: str,
    end: str,
    *,
    capital: float,
    fee_bps: float,
    leverage: float = LEVERAGE,
) -> dict[str, Any]:
    from quant.backtest.book_engine import BookNautilusEngine, naive_panel
    from quant.core.clock import realized_periods_per_year
    from quant.experiment.book_e2e import book_e2e_check, trim_bars_to_span

    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    ws = w[(w.index >= lo) & (w.index <= hi)]
    ppy = realized_periods_per_year(pd.DatetimeIndex(ws.index))
    t0 = time.time()
    res = book_e2e_check(
        ws,
        bars,
        market=MARKET,
        fee_bps=fee_bps,
        starting_balance=capital,
        periods_per_year=ppy,
        engine=BookNautilusEngine(
            starting_balance=capital, commission_bps=fee_bps, leverage=leverage
        ),
    )
    secs = time.time() - t0
    book = res.book
    close = naive_panel(trim_bars_to_span(bars, ws.index.min(), ws.index.max()), "close")
    vec = research_net(close, ws, fee_bps)
    e2e = book.equity.copy()
    e2e.index = _naive(e2e.index)
    e2e_r = e2e.pct_change(fill_method=None).dropna()
    te = (e2e_r - vec.reindex(e2e_r.index).fillna(0.0)).std() * np.sqrt(ppy)
    sk = book.skipped
    reasons = sk["reason"].value_counts().to_dict() if len(sk) else {}
    fills = book.fills
    fdates = _naive(pd.Index(fills["ts"])) if len(fills) else pd.DatetimeIndex([])
    stale_fills = int(
        sum(d in stale.get(str(c), set()) for d, c in zip(fdates, fills["code"], strict=True))
    )
    notional = (fills["qty"].abs() * fills["px"]) if len(fills) else pd.Series(dtype=float)
    years = len(ws) / ppy
    out: dict[str, Any] = {
        "span": [str(t.date()) for t in res.span or ()],
        "periods_per_year": ppy,
        "capital_usd": capital,
        "fee_bps": fee_bps,
        "leverage": leverage,
        "vector_cagr": res.vector_cagr,
        "e2e_cagr": res.e2e_cagr,
        "gap_bps": res.gap_bps,
        "book_e2e_verdict": res.verdict,
        "vector_tradable": _ann(vec, ppy),
        "e2e": _ann(e2e_r, ppy),
        "te_e2e_vs_vector": float(te),
        "n_fills": len(fills),
        "fills_per_year": len(fills) * ppy / max(len(ws), 1),
        "median_fill_notional_usd": float(notional.median()) if len(notional) else None,
        "min_fill_notional_usd": float(notional.min()) if len(notional) else None,
        "skipped_by_reason": {str(k): int(v) for k, v in reasons.items()},
        "denied_or_rejected": int(sum(reasons.get(r, 0) for r in ("denied", "rejected"))),
        "risk_denied": int(reasons.get("risk_denied", 0)),
        "lot_skips": int(reasons.get("lot", 0)),
        "stale_fills": stale_fills,
        "stale_fill_share": stale_fills / max(len(fills), 1),
        "constraints": book.constraints,
        "max_dd_e2e": float((e2e / e2e.cummax() - 1.0).min()),
        "fills_by_leg": fills_by_leg(fills, close, float(e2e.mean()), years),
        # report-only (added after run 1): the e2e and tradable-vector Sharpe on podAC's 5 folds
        "per_fold_sharpe_on_podac_folds": {
            f"{a}..{b}": {
                "e2e": _ann(e2e_r[(e2e_r.index >= a) & (e2e_r.index <= b)], ppy)["sharpe"],
                "vector_tradable": _ann(vec[(vec.index >= a) & (vec.index <= b)], ppy)["sharpe"],
            }
            for a, b in PODAC_FOLDS
            if pd.Timestamp(a) >= lo
        },
        "seconds": round(secs, 1),
    }
    if research_close is not None and w_research is not None:
        rc = research_close.copy()
        rc.index = _naive(rc.index)
        wr = w_research.copy()
        wr.index = _naive(wr.index)
        rc = rc[(rc.index >= lo) & (rc.index <= hi)]
        rn = research_net(rc, wr.reindex(rc.index).fillna(0.0), fee_bps)
        ppy_r = realized_periods_per_year(pd.DatetimeIndex(rc.index))
        out["research_vector_index_legs"] = _ann(rn, ppy_r)
        out["instrument_basis_gap_bps"] = (
            out["vector_tradable"]["cagr"] - out["research_vector_index_legs"]["cagr"]
        ) * 1e4
    print(
        f"[{start}..{end} ${capital:,.0f} fee {fee_bps} lev {leverage}] vec {res.vector_cagr:+.4f}"
        f" e2e {res.e2e_cagr:+.4f} gap {res.gap_bps:+.1f} | e2e SR {out['e2e']['sharpe']:.3f}"
        f" vecSR {out['vector_tradable']['sharpe']:.3f} TE {te:.4f} fills {len(fills)}"
        f" skipped {out['skipped_by_reason']} stale {stale_fills} ({secs:.0f}s)",
        flush=True,
    )
    return out


def run_all(
    w: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    stale: dict[str, set[pd.Timestamp]],
    full_start: str,
    research_close: pd.DataFrame | None = None,
    w_research: pd.DataFrame | None = None,
    *,
    headline_only: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {"full": {}, "oos": {}}
    wins = (("full", full_start), ("oos", OOS_START))
    for name, cap in CAPITALS.items():
        if headline_only and name != HEADLINE:
            continue
        for win, start in wins:
            out[win][name] = measure(
                w,
                bars,
                stale,
                research_close,
                w_research,
                start,
                PANEL_END,
                capital=cap,
                fee_bps=FEE_BPS,
            )
    if not headline_only:
        for win, start in wins:
            out[win]["diag_headline_2x_cost"] = measure(
                w,
                bars,
                stale,
                research_close,
                w_research,
                start,
                PANEL_END,
                capital=CAPITALS[HEADLINE],
                fee_bps=FEE_2X_BPS,
            )
    return out


def judge(res: dict[str, Any], audit_failed: bool) -> dict[str, Any]:
    hf, ho = res["full"][HEADLINE], res["oos"][HEADLINE]
    validity = {
        "V1_no_audit_fail": not audit_failed,
        "V2_stale_fill_share_le_1pct": max(hf["stale_fill_share"], ho["stale_fill_share"])
        <= MAX_STALE_FILL_SHARE,
    }
    checks = {
        "E1_full_abs_gap_le_200": abs(hf["gap_bps"]) <= WARN_GAP_BPS,
        "E2_oos_abs_gap_le_200": abs(ho["gap_bps"]) <= WARN_GAP_BPS,
        "E3_oos_e2e_net_sharpe_ge_0.304": ho["e2e"]["sharpe"] >= E3_SHARPE_FLOOR,
        "E4_account_holds_book": all(
            h["denied_or_rejected"] == 0 and h["risk_denied"] == 0 and h["lot_skips"] == 0
            for h in (hf, ho)
        ),
    }
    valid = all(validity.values())
    verdict = "INVALID" if not valid else "PASS" if all(checks.values()) else "FAIL"
    failed = [k for k, v in checks.items() if not v]
    return {
        "execution_verdict": verdict,
        "checks": checks,
        "validity": validity,
        "failed": failed,
        "e1_gap_bps": hf["gap_bps"],
        "e2_gap_bps": ho["gap_bps"],
        "e3_oos_e2e_sharpe": ho["e2e"]["sharpe"],
        "denied_or_rejected_headline": hf["denied_or_rejected"] + ho["denied_or_rejected"],
        "recommendation": (
            "research PASS (#748) + execution PASS => PM may mark qs-2ytu.14 confirmed "
            "(the confirmed book is the ETF implementation, sized to late-fold SR ~0.4)"
            if verdict == "PASS"
            else f"execution {verdict} ({', '.join(failed) or 'validity'}) => NOT confirmed"
        ),
    }


# ================================================================================ synthetic ==
def synthetic_inputs(
    *, tradable: str
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """podAC's synthetic ``rebal`` world (the planted effect) and its weights. ``tradable``:

    * ``"same"`` -- the listings ARE the research legs, each on its own market's sessions only
      (exercises the union carry): execution should cost ~nothing and E3 should pass;
    * ``"noise"`` -- the listings are independent random walks with the legs' volatility: the
      execution itself is just as clean (E1/E2 pass) but the planted effect is gone, so E3 must
      fail -- the gate separates "cannot execute" from "the instruments do not carry it"."""
    br = _breadth()
    podac = _load("podac_eval", HERE.parent / "podAC_pension_breadth" / "eval.py")
    close = podac.synthetic_bundle(effect="rebal")["close"]
    close = close[close.index >= pd.Timestamp("2008-01-01", tz="UTC")]
    w = br.pooled_weights(close, br.PRIMARY)
    rng = np.random.default_rng(7)
    bars: dict[str, pd.DataFrame] = {}
    for leg in LEGS:
        m = leg.split("_")[0]
        sub = br.market_sessions_frame(close, m)[leg]
        px = sub.to_numpy(dtype=float)
        if tradable == "noise":
            r = pd.Series(px).pct_change().fillna(0.0).to_numpy()
            px = 100.0 * np.cumprod(1.0 + rng.normal(0.0, r.std(), len(r)))
        px = px / px[0] * 50.0
        bars[leg] = pd.DataFrame(
            {"ts": sub.index, "open": px, "high": px, "low": px, "close": px, "volume": 1e8}
        )
    return close, w, bars


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--gate", action="store_true", help="local: run the engine on exec_inputs/")
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAD_pension_exec",
        "ticket": "qs-2ytu.15",
        "research_ticket": "qs-2ytu.14",
        "family": FAMILY,
        "n_trials": N_TRIALS,
        "n_trials_new_this_pod": 0,
        "trial_accounting": "execution measurement on podAC's research-PASS weights; 0 new trials "
        "(same weights, no re-fit, no new arm); no ledger row",
        "pre_registration": "research/pods/podAD_pension_exec/README.md",
        "instrument_study": "research/pods/podAD_pension_exec/results_instrument_study.json",
        "instruments": {k: f"{e}/{c}" for k, (e, c) in CHOSEN.items()},
        "market": MARKET,
        "fee_bps": FEE_BPS,
        "thresholds": {
            "E1_E2_abs_gap_bps": WARN_GAP_BPS,
            "E3_oos_e2e_net_sharpe": E3_SHARPE_FLOOR,
            "V2_max_stale_fill_share": MAX_STALE_FILL_SHARE,
        },
    }
    if args.synthetic:
        controls: dict[str, Any] = {}
        for name, mode in (("positive_control_same", "same"), ("negative_control_noise", "noise")):
            close, w, raw_bars = synthetic_inputs(tradable=mode)
            bars, stale, union = carry_onto_union(raw_bars)
            wu = weights_on(w, union)
            res = run_all(wu, bars, stale, str(union.min().date()), close, w, headline_only=True)
            j = judge(res, audit_failed=False)
            controls[name] = {"judgement": j, **res}
            print(f"== {name}: {j['execution_verdict']} failed={j['failed']}", flush=True)
        pos, neg = controls["positive_control_same"], controls["negative_control_noise"]
        result["controls"] = controls
        result["controls_ok"] = bool(
            pos["judgement"]["execution_verdict"] == "PASS"
            and neg["judgement"]["execution_verdict"] == "FAIL"
            and neg["judgement"]["failed"] == ["E3_oos_e2e_net_sharpe_ge_0.304"]
        )
        result["verdict"] = "SYNTHETIC (controls only -- not evidence)"
        out = HERE / "results_synthetic.json"
    elif args.gate:
        if not (INPUTS / "weights.parquet").exists():
            print(f"no inputs at {INPUTS}: run the fornax dump first (README Run)")
            return 1
        w = pd.read_parquet(INPUTS / "weights.parquet")
        research_close = pd.read_parquet(INPUTS / "research_close.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        meta = json.loads((INPUTS / "meta.json").read_text())
        raw_bars = {
            str(c): g.drop(columns="code").reset_index(drop=True) for c, g in long.groupby("code")
        }
        bars, stale, union = carry_onto_union(raw_bars)
        wu = weights_on(w, union)
        full_start = str(union.min().date())
        audit_failed = any(a["worst"] == "fail" for a in meta["audit_bars"].values())
        res = run_all(wu, bars, stale, full_start, research_close, w)
        j = judge(res, audit_failed)
        result.update(
            {
                "verdict": j["execution_verdict"],
                "judgement": j,
                "inputs_meta": meta,
                "full_start": full_start,
                "stale_bars_per_leg": {k: len(v) for k, v in stale.items()},
                **res,
            }
        )
        print(json.dumps(j, indent=2, default=str))
        out = HERE / "results_exec_gate.json"
    else:
        return dump()
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
