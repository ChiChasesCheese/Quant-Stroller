"""podX (qs-2ytu.12): re-gate the IC basis sleeve as the DEPLOYABLE book -- IC integer lots + the
510500 ETF residual -- on a clean full-window ETF history, under #736's original E1/E2/E3.

No new alpha trial. Everything held is inherited and imported, never re-implemented:

- IC weights + contract bars: podR's ``exec_e2e.dump`` (the #734 ``ic_rolldown`` roll rule);
- ETF residual rule + the measurement (pure-IC vector target, CNY 5 min-fee post-hoc, TE):
  podW's ``exec_mixed.residual_panel`` / ``measure`` (#739);
- the gate: ``book_e2e_check``, now measuring over the weight panel's own span (qs-6ig8).

What is new is only the ETF *data*: jqdata's official 510500 NAV (``fund_nav``) turned into a
total-return bar series (README "剩余名义工具"), replacing EODHD's (2019-04-29..05-06 ~5x
mislevel, 2022-08-26 mis-dated split).

    # fornax (jqdata + the IC dump)
    PYTHONPATH=src python research/pods/podX_ic_regate/exec_regate.py --dump
    # local, after rsyncing exec_inputs/ back (repo-pinned nautilus-trader)
    uv run python research/pods/podX_ic_regate/exec_regate.py
    uv run python research/pods/podX_ic_regate/exec_regate.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PODS = HERE.parent
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed
FAMILY = "cn_index_futures_basis"
N_TRIALS = 2  # inherited from #734; this pod charges 0 (execution measurement)
ETF = "510500.XSHG"
OOS_START = "2020-12-02"  # #734's first scored OOS day
CAPITALS = {
    "headline_cny_3.5m": 3_500_000.0,
    "diag_cny_500k": 500_000.0,
    "diag_cny_100m": 100_000_000.0,
}
WARN_GAP_BPS = 200.0  # #736 E1/E2 = book_e2e_check's default threshold, unchanged
EVENT_TOL = 0.003  # |acc ret - unit ret| > 30 bps marks a split / dividend day
ETF_VOLUME = 1e8  # constant depth: liquidity is not binding (README), not modelled
RESEARCH_OOS_ANN_EXCESS = 0.0809  # #734 headline OOS annualised excess


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _podr() -> Any:
    return _load("podr_exec_e2e", PODS / "podR_ic_basis" / "exec_e2e.py")


def _podw() -> Any:
    return _load("podw_exec_mixed", PODS / "podW_ic_sizing" / "exec_mixed.py")


def _git_head() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE
    ).stdout.strip()


# ------------------------------------------------------------------------------- fornax dump --
def dump() -> None:
    """fornax: podR's IC inputs (same function as #736/#739) + the raw 510500 rows."""
    from quant.data.cn_ashare import cn_archive_root, cn_index_close, cn_root

    INPUTS.mkdir(exist_ok=True)
    podr = _podr()
    podr.INPUTS = INPUTS  # write podR's weights/bars dump into THIS pod's inputs dir
    podr.dump()
    nav_dir = cn_root() / "fund_nav"
    rows = [pd.read_parquet(f) for f in sorted(nav_dir.glob("nav_*.parquet"))]
    nav = pd.concat([r[r["code"] == ETF] for r in rows], ignore_index=True)
    nav.to_parquet(INPUTS / "etf_510500_jq_fund_nav.parquet")
    csi = cn_index_close("000905.XSHG")
    csi.rename("close").rename_axis("ts").reset_index().to_parquet(INPUTS / "csi500_close.parquet")
    eod = cn_archive_root() / "eodhd"  # opt-in vendor: cross-check ONLY, never traded
    for kind, sub in (("eod", "eod"), ("div", "actions/dividends"), ("split", "actions/splits")):
        fp = eod / sub / "SHG" / "510500.parquet"
        if fp.is_file():
            pd.read_parquet(fp).to_parquet(INPUTS / f"eodhd_510500_{kind}.parquet")
    meta = json.loads((INPUTS / "meta.json").read_text())
    meta["etf"] = {
        "source": "jqdata cn_stock/fund_nav (cn_root())",
        "rows": len(nav),
        "span": [str(nav["date"].min()), str(nav["date"].max())],
        "git": _git_head(),
    }
    (INPUTS / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    print(f"dumped IC inputs + {len(nav)} 510500 NAV rows -> {INPUTS}")


# ------------------------------------------------------------------------------ ETF TR bars --
def etf_tr_bars(nav: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """jqdata 510500 NAV -> total-return engine bars (README rule, the only configuration).

    ``r_t = u_t/u_{t-1} - 1`` on ordinary days; on a corporate-action day (the accumulated NAV's
    return departs from the unit NAV's by > ``EVENT_TOL``) the accumulated NAV's return, which
    adds the distribution back and is continuous through share splits. Level anchored to the
    last unit NAV (backward-adjusted). OHLC = TR (one end-of-day value), constant volume."""
    d = nav.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.drop_duplicates("date").sort_values("date").set_index("date")
    u, a = d["unit_net_value"].astype(float), d["acc_net_value"].astype(float)
    ru, ra = u.pct_change(fill_method=None), a.pct_change(fill_method=None)
    event = (ra - ru).abs() > EVENT_TOL
    r = ru.where(~event, ra).fillna(0.0)
    tr = (1.0 + r).cumprod()
    tr = tr * float(u.iloc[-1]) / float(tr.iloc[-1])
    events = [
        {
            "date": str(t.date()),
            "unit_ret": float(ru.loc[t]),
            "acc_ret_used": float(ra.loc[t]),
            "kind": "split/merge" if abs(ru.loc[t]) > 0.05 + abs(ra.loc[t]) else "distribution",
            # cash per share implied if it were a distribution: (1+ra)*u_{t-1} - u_t
            "implied_div_per_unit": float((1.0 + ra.loc[t]) * u.shift(1).loc[t] - u.loc[t]),
        }
        for t in r.index[event]
    ]
    ts = pd.DatetimeIndex(tr.index).tz_localize("UTC")
    bars = pd.DataFrame(
        {
            "ts": ts,
            "open": tr.to_numpy(),
            "high": tr.to_numpy(),
            "low": tr.to_numpy(),
            "close": tr.to_numpy(),
            "volume": ETF_VOLUME,
        }
    )
    return bars, events


def audit_etf(
    bars: pd.DataFrame,
    events: list[dict[str, Any]],
    span: tuple[pd.Timestamp, pd.Timestamp],
    fut_days: pd.DatetimeIndex,
    nav: pd.DataFrame,
    csi: pd.DataFrame | None = None,
    eodhd: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """``audit_bars`` on the window + alignment with the IC calendar + sanity receipts
    (vs CSI500 price index) + the EODHD cross-check (report-only)."""
    from quant.core.symbols import Symbol
    from quant.data.quality import audit_bars

    lo, hi = span
    win = bars[(bars["ts"] >= lo) & (bars["ts"] <= hi)].reset_index(drop=True)
    rep = audit_bars(
        win[["ts", "open", "high", "low", "close", "volume"]],
        Symbol.parse(f"cn.stock.{ETF}"),
        source="jqdata.fund_nav",
    )
    report = rep.to_dict()
    days = pd.DatetimeIndex(win["ts"])
    fd = fut_days[(fut_days >= lo) & (fut_days <= hi)]
    ret = win.set_index("ts")["close"].pct_change(fill_method=None)
    out: dict[str, Any] = {
        "window": [str(lo.date()), str(hi.date())],
        "n_bars": len(win),
        "audit_failed": not rep.ok,
        "audit_worst": report["worst"],
        "audit_checks": report["checks"],
        "ic_days_missing_etf_bar": len(fd.difference(days)),
        "etf_days_not_ic_days": len(days.difference(fd)),
        "abs_daily_ret_gt_10pct": [str(t.date()) for t in ret.index[ret.abs() > 0.10]],
        "events_in_window": [e for e in events if lo <= pd.Timestamp(e["date"], tz="UTC") <= hi],
        "tr_total_return": float(win["close"].iloc[-1] / win["close"].iloc[0] - 1.0),
    }
    if csi is not None and len(csi):
        c = csi.set_index("ts")["close"].reindex(days).ffill()
        rc = c.pct_change(fill_method=None)
        yr = pd.DataFrame({"etf": ret, "csi": rc}).dropna()
        by = (1.0 + yr).groupby(yr.index.year).prod() - 1.0
        out["vs_csi500_price"] = {
            "daily_corr": float(yr["etf"].corr(yr["csi"])),
            "annual_etf_tr_minus_index_price": {
                str(k): float(v) for k, v in (by["etf"] - by["csi"]).items()
            },
        }
    if eodhd:
        n = nav.copy()
        n["date"] = pd.to_datetime(n["date"])
        u = n.drop_duplicates("date").set_index("date")["unit_net_value"].astype(float)
        e = eodhd.get("eod")
        if e is not None:
            e = e.assign(date=pd.to_datetime(e["date"])).set_index("date")
            prem = (e["close"] / u.reindex(e.index) - 1.0).dropna()
            prem = prem[(prem.index >= lo.tz_localize(None)) & (prem.index <= hi.tz_localize(None))]
            out["eodhd_close_vs_jq_nav_premium"] = {
                "median": float(prem.median()),
                "p01": float(prem.quantile(0.01)),
                "p99": float(prem.quantile(0.99)),
                "days_abs_gt_5pct": [str(t.date()) for t in prem.index[prem.abs() > 0.05]],
            }
        for kind in ("div", "split"):
            x = eodhd.get(kind)
            if x is not None:
                cols = [c for c in ("date", "value", "split") if c in x.columns]
                out[f"eodhd_{kind}"] = x[cols].astype(str).to_dict("records")
    return out


# ------------------------------------------------------------------------------- measurement --
def _capture(podw: Any) -> list[Any]:
    """Record every ``book_e2e_check`` result podW's ``measure`` produces (before, after) so the
    IC-leg lot skips can be read per code -- podW's own receipt only counts reasons."""
    seen: list[Any] = []
    real = podw.book_e2e_check

    def wrapped(*a: Any, **k: Any) -> Any:
        res = real(*a, **k)
        seen.append(res)
        return res

    podw.book_e2e_check = wrapped
    return seen


def run(
    w: pd.DataFrame, bars: dict[str, pd.DataFrame], etf: pd.DataFrame, valid: bool
) -> dict[str, Any]:
    podw = _podw()
    seen = _capture(podw)
    out: dict[str, Any] = {"full": {}, "oos": {}}
    for name, cap in CAPITALS.items():
        for win, start in (("full", None), ("oos", OOS_START)):
            seen.clear()
            r = podw.measure(w, bars, etf, cap, start)
            before, after = seen[0], seen[1]
            sk = after.book.skipped
            ic_lot = sk[(sk["reason"] == "lot") & (sk["code"] != ETF)] if len(sk) else sk
            etf_lot = sk[(sk["reason"] == "lot") & (sk["code"] == ETF)] if len(sk) else sk
            r["after_mixed"]["ic_lot_skips"] = len(ic_lot)
            r["after_mixed"]["etf_lot_skips"] = len(etf_lot)
            r["after_mixed"]["book_e2e_span"] = [str(t.date()) for t in after.span or ()]
            r["before_futures_only"]["book_e2e_span"] = [str(t.date()) for t in before.span or ()]
            r["etf_data_valid"] = valid
            out[win][name] = r
            b, a = r["before_futures_only"], r["after_mixed"]
            print(
                f"[{win} {name}] vec {r['vector_pure_ic_cagr']:+.4f} | before e2e "
                f"{b['e2e_cagr']:+.4f} gap {b['gap_bps']:+.1f} | after e2e "
                f"{a['e2e_cagr_min_fee_floored']:+.4f} gap {a['gap_bps']:+.1f} "
                f"TE {a['te_vs_vector']:.4f} etf {a['etf_frac_mean']:.3f} lots "
                f"{a['contracts_held_min']:.0f}-{a['contracts_held_max']:.0f} ic_lot_skip "
                f"{a['ic_lot_skips']} mism {a['prepass_vs_engine_contract_mismatches']}",
                flush=True,
            )
    out["fixed_gate_on_736_call_shape"] = receipt_736(w, bars)
    return out


def receipt_736(w: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """qs-6ig8 receipt: #736's exact OOS call (OOS-slice weights + FULL-history bars, podR's
    ``_one``, market-calendar annualisation) through the FIXED gate -- must now land on the
    window-trimmed number (-224.7 on the real dump), not the diluted -107."""
    from quant.experiment.book_e2e import book_e2e_check

    oos = w.loc[w.index >= pd.Timestamp(OOS_START, tz=pd.DatetimeIndex(w.index).tz)]
    res = book_e2e_check(oos, bars, market="cn.futures", starting_balance=3_500_000.0)
    r = {
        "vector_cagr": res.vector_cagr,
        "e2e_cagr": res.e2e_cagr,
        "gap_bps": res.gap_bps,
        "verdict": res.verdict,
        "span": [str(t.date()) for t in res.span or ()],
        "periods_per_year": res.book.periods_per_year,
    }
    print(f"[qs-6ig8 receipt] #736 call shape on fixed gate: gap {r['gap_bps']:+.1f} {r['span']}")
    return r


def judge(res: dict[str, Any]) -> dict[str, Any]:
    hf = res["full"]["headline_cny_3.5m"]
    ho = res["oos"]["headline_cny_3.5m"]
    af, ao = hf["after_mixed"], ho["after_mixed"]
    valid = bool(hf["etf_data_valid"]) and min(af["etf_min_qty"], ao["etf_min_qty"]) >= 0
    checks = {
        "E1_full_abs_gap_le_200": abs(af["gap_bps"]) <= WARN_GAP_BPS,
        "E2_oos_abs_gap_le_200": abs(ao["gap_bps"]) <= WARN_GAP_BPS,
        "E3_ge_1_lot_always": all(
            a["contracts_held_min"] >= 1 and a["ic_lot_skips"] == 0 for a in (af, ao)
        ),
    }
    verdict = "INVALID" if not valid else "PASS" if all(checks.values()) else "FAIL"
    return {
        "execution_verdict": verdict,
        "checks": checks,
        "valid": valid,
        "e1_gap_bps": af["gap_bps"],
        "e2_gap_bps": ao["gap_bps"],
        "before_futures_only_oos_gap_bps": ho["before_futures_only"]["gap_bps"],
        "implied_oos_ann_excess_after_execution": RESEARCH_OOS_ANN_EXCESS + ao["gap_bps"] / 1e4,
        "recommendation": (
            "research PASS (#734) + execution PASS + honesty pre-gate PASS (#736, same stream) "
            "=> recommend confirmed (PM decides)"
            if verdict == "PASS"
            else f"execution {verdict} => NOT confirmed"
        ),
    }


# ---------------------------------------------------------------------------------- synthetic --
def synthetic_nav(px: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """A NAV frame whose TOTAL return is ``px``'s, with one share split (x323/282) and one
    distribution injected into the unit NAV -- the TR builder must undo both (positive
    control) where naive unit-NAV returns would print them as -12.7% / -1.6% days."""
    n = len(px)
    i_split, i_div = n // 3, 2 * n // 3
    shares = np.ones(n)
    shares[i_split:] *= 323.0 / 282.0
    unit = px.to_numpy() / shares
    div = 0.016 * unit[i_div]
    unit[i_div:] = unit[i_div:] * (1.0 - div / unit[i_div])  # cash out, reinvest nothing
    acc = px.to_numpy() / px.iloc[0] * 1.0  # accumulated NAV tracks the total return
    nav = pd.DataFrame(
        {"date": px.index, "code": ETF, "unit_net_value": unit, "acc_net_value": acc}
    )
    return nav, px


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true", help="fornax: dump IC + 510500 inputs")
    ap.add_argument("--synthetic", action="store_true", help="offline smoke + TR control")
    args = ap.parse_args()
    if args.dump:
        dump()
        return
    extra: dict[str, Any] = {}
    if args.synthetic:
        w, bars, raw = _podw().synthetic()
        px = pd.Series(raw["close"].to_numpy(), index=pd.to_datetime(raw["date"]))
        nav, true_tr = synthetic_nav(px)
        etf, events = etf_tr_bars(nav)
        got = etf.set_index("ts")["close"]
        err = np.abs(got.pct_change().to_numpy()[1:] - true_tr.pct_change().to_numpy()[1:])
        naive = pd.Series(nav["unit_net_value"].to_numpy()).pct_change().abs().max()
        extra["tr_positive_control"] = {
            "events_detected": events,
            "max_abs_daily_ret_err": float(err.max()),
            "naive_unit_nav_max_abs_daily_ret": float(naive),
            "passed": bool(err.max() < 1e-9 and len(events) == 2 and naive > 0.1),
        }
        csi = eod = None
        label, out_path = "exec_regate_synthetic", HERE / "results_synthetic.json"
    else:
        if not (INPUTS / "weights.parquet").exists():
            raise SystemExit(f"no inputs at {INPUTS}: see README 跑法")
        w = pd.read_parquet(INPUTS / "weights.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        bars = {
            str(c): g.drop(columns="code").reset_index(drop=True) for c, g in long.groupby("code")
        }
        nav = pd.read_parquet(INPUTS / "etf_510500_jq_fund_nav.parquet")
        etf, events = etf_tr_bars(nav)
        csi = pd.read_parquet(INPUTS / "csi500_close.parquet")
        eod = {
            k: pd.read_parquet(INPUTS / f"eodhd_510500_{k}.parquet")
            for k in ("eod", "div", "split")
            if (INPUTS / f"eodhd_510500_{k}.parquet").exists()
        }
        extra["inputs_meta"] = json.loads((INPUTS / "meta.json").read_text())
        label, out_path = "exec_regate", HERE / "results_exec_regate.json"
    widx = pd.DatetimeIndex(w.index)
    span = (pd.Timestamp(widx.min()), pd.Timestamp(widx.max()))
    span = tuple(t.tz_localize("UTC") if t.tz is None else t for t in span)  # type: ignore[assignment]
    fut_days = pd.DatetimeIndex(sorted({t for b in bars.values() for t in b["ts"]}))
    audit = audit_etf(etf, events, span, fut_days, nav, csi, eod)
    valid = not audit["audit_failed"]
    print(f"ETF audit failed={audit['audit_failed']} events={len(audit['events_in_window'])}")
    res = run(w, bars, etf, valid)
    j = judge(res)
    result = {
        "pod": "podX_ic_regate",
        "ticket": "qs-2ytu.12",
        "bug": "qs-6ig8",
        "family": FAMILY,
        "label": label,
        "verdict": j["execution_verdict"],
        "judgement": j,
        "n_trials": N_TRIALS,
        "trial_accounting": "execution measurement on the research-PASS ic_rolldown sleeve; 0 new "
        "trials (same weights/contracts/roll rule; podW residual rule; only the ETF data changed)",
        "residual_instrument": f"cn.stock.{ETF}: jqdata fund_nav total-return bars (README)",
        "vector_target": "pure 100% notional rolled IC (podW definition)",
        "min_fee": "CNY 5 floored post-hoc per ETF fill (qs-qhxw not fixed)",
        "cash_yield": 0.0,
        "etf_audit": audit,
        **extra,
        **res,
    }
    print(json.dumps(j, indent=2))
    out_path.write_text(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
