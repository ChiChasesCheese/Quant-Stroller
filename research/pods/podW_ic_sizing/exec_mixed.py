"""podW (qs-2ytu.11): the confirmed long-IC roll at <$0.5M with the integer-contract residual
parked in the CSI500 ETF 510500 -- one mixed cn.futures + cn.stock book through ``book_e2e``.

No new alpha trial. The IC weight panel is podR's pre-registered roll (``podR_ic_basis/
exec_e2e.build_weights`` -> the same ``weights.parquet`` / ``bars.parquet`` dump, imported via
podR's own module); the only addition is the ETF residual, a deterministic function of the
integer-contract rounding (README "剩余名义再平衡规则"), never of a signal.

The mixed book needs the per-column ``market`` mapping added in this PR (qs-k2rm): the IC
contracts trade on ``cn.futures`` (lot 200 units, 0.5 bps), the ETF on ``cn.stock`` (lot 100,
2.5 bps, no-short, T+1) -- one shared cash account.

    uv run python research/pods/podW_ic_sizing/exec_mixed.py              # real (exec_inputs/)
    uv run python research/pods/podW_ic_sizing/exec_mixed.py --synthetic  # offline smoke
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.book_engine import rebalance_dates
from quant.backtest.metrics import compute_metrics
from quant.core.instruments import instrument_spec
from quant.core.market_structure import MarketStructure
from quant.experiment.book_e2e import book_e2e_check
from quant.portfolio.sizing import target_shares

HERE = Path(__file__).resolve().parent
PODR = HERE.parent / "podR_ic_basis"
INPUTS = HERE / "exec_inputs"  # gitignored: vendor-derived parquet, never committed
FAMILY = "cn_index_futures_basis"
N_TRIALS = 2  # inherited from #734; this pod charges 0 (execution measurement)
FUT, STK = "cn.futures", "cn.stock"
ETF = "510500.XSHG"
OOS_START = "2020-12-02"  # #734's first scored OOS day
CAPITALS = {"headline_cny_3.5m": 3_500_000.0, "honesty_cny_500k": 500_000.0}
MIN_FEE_CNY = 5.0  # cn.stock broker floor; BookNautilusEngine doesn't charge it (qs-qhxw)
W1_GAP_BPS = 30.0
W2_TE = 0.01


def _load_podr() -> Any:
    spec = importlib.util.spec_from_file_location("podr_exec_e2e", PODR / "exec_e2e.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------------------------ ETF bars --
def etf_bars(raw: pd.DataFrame, limit: float) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """EODHD 510500 -> engine bars on the ETF's own total-return scale (``adjusted_close``):
    OHLC scaled by adjusted/close, volume inversely (turnover unchanged). A bar that moves by
    more than the exchange's price limit is physically impossible for an index ETF -> replaced
    flat by the prior adjusted close and recorded (pre-registered: 2022-08-26)."""
    d = raw.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").set_index("date")
    f = d["adjusted_close"] / d["close"]
    out = pd.DataFrame(
        {
            "open": d["open"] * f,
            "high": d["high"] * f,
            "low": d["low"] * f,
            "close": d["adjusted_close"],
            "volume": (d["volume"] / f).clip(lower=1.0),
        }
    )
    fixes: list[dict[str, Any]] = []
    ret = out["close"].pct_change(fill_method=None)
    nxt = ret.shift(-1)
    limit = limit + 0.005  # a real limit day prints ±10.00x% on the adjusted scale (2015)
    for day in ret.index[ret.abs() > limit]:
        if abs(ret.loc[day]) <= limit:  # healed by patching the spike before it
            continue
        i = out.index.get_loc(day)
        prev = float(out["close"].iloc[i - 1])
        # an isolated spike reverts next bar -> replace flat. Anything else (a multi-day bad
        # level, a >limit move that sticks) is NOT patched: recorded as unfixed, and any
        # window containing one is marked data-invalid for the ETF leg (results `data_valid`)
        spike = bool(
            np.sign(nxt.loc[day]) == -np.sign(ret.loc[day]) and abs(nxt.loc[day]) > limit / 2
        )
        fixes.append(
            {
                "date": str(day.date()),
                "adj_ret": float(ret.loc[day]),
                "fixed": spike,
                "replaced_with": prev if spike else None,
            }
        )
        if spike:
            out.loc[day, ["open", "high", "low", "close"]] = prev
            ret = out["close"].pct_change(fill_method=None)
            nxt = ret.shift(-1)
    out.index = out.index.tz_localize("UTC")
    return out.rename_axis("ts").reset_index(), fixes


# ---------------------------------------------------------------------------- residual pre-pass --
def residual_panel(
    w_ic: pd.DataFrame, close: pd.DataFrame, etf_close: pd.Series, capital: float
) -> tuple[pd.DataFrame, pd.Series]:
    """Deterministic pre-pass of the engine's own sizing (``target_shares``, same lots, same
    fees, closes) so the ETF weight on each IC rebalance day = the notional the integer
    contracts leave undeployed: ``max(0, sum w_ic - n*200*F/NAV)``. Between IC rebalances
    the ETF weight is held (no trade). Returns the mixed panel and the pre-pass contract
    count per rebalance day (the validity check compares it to the engine's)."""
    fut_lot, etf_lot = instrument_spec(FUT).lot_size, instrument_spec(STK).lot_size
    fut_fee, etf_fee = instrument_spec(FUT).fee_bps / 1e4, instrument_spec(STK).fee_bps / 1e4
    idx = close.index
    w = w_ic.reindex(idx).fillna(0.0)
    close = close.ffill()  # the engine marks a code at its last seen close, as here
    reb = rebalance_dates(w)
    cash, pos, etf_pos = capital, dict.fromkeys(w.columns, 0.0), 0.0
    w_etf = pd.Series(np.nan, index=idx)
    n_planned: dict[pd.Timestamp, float] = {}
    for ts in idx:
        px = close.loc[ts]
        pe = float(etf_close.loc[ts])
        if not reb.loc[ts]:
            continue
        nav = cash + sum(q * float(px[c]) for c, q in pos.items() if q) + etf_pos * pe
        deployed = 0.0
        for c in w.columns:
            tw = float(w.loc[ts, c])
            if tw == 0.0 and pos[c] == 0.0:
                continue
            tgt = target_shares(nav, tw, float(px[c]), lot=fut_lot)
            dq = tgt - pos[c]
            cash -= dq * float(px[c]) + abs(dq) * float(px[c]) * fut_fee
            pos[c] = tgt
            deployed += tgt * float(px[c])
        n_planned[ts] = sum(pos.values()) / fut_lot
        we = max(0.0, float(w.loc[ts].sum()) - deployed / nav) if nav > 0 else 0.0
        w_etf.loc[ts] = we
        tgt_e = target_shares(nav, we, pe, lot=etf_lot)
        dq = tgt_e - etf_pos
        cash -= dq * pe + abs(dq) * pe * etf_fee
        etf_pos = tgt_e
    mixed = w.copy()
    mixed[ETF] = w_etf.ffill().fillna(0.0)
    return mixed, pd.Series(n_planned, name="contracts_planned")


# ------------------------------------------------------------------------------- measurement --
def vector_equity(w: pd.DataFrame, close: pd.DataFrame, fee_bps: float) -> pd.Series:
    """The pure-vector target's equity: ``vector_book_cagr``'s exact recursion (same enforce,
    same t-1 decision, same per-side fee), kept as a curve so TE can be measured."""
    w = MarketStructure.from_market(FUT).enforce(w.reindex(close.index).fillna(0.0), close)
    ret = close.pct_change(fill_method=None).fillna(0.0)
    turnover = (w - w.shift(1, fill_value=0.0)).abs().sum(axis=1)
    net = (w.shift(1, fill_value=0.0) * ret).sum(axis=1) - turnover * fee_bps / 1e4
    return (1.0 + net).cumprod()


def _naive(s: pd.Series) -> pd.Series:
    s = s.copy()
    idx = pd.DatetimeIndex(s.index)
    s.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
    return s


def _held_units(fills: pd.DataFrame, days: pd.DatetimeIndex, cols: pd.Index) -> pd.DataFrame:
    """End-of-day units held per code, from the engine's real fills."""
    if fills.empty:
        return pd.DataFrame(0.0, index=days, columns=cols)
    day = pd.DatetimeIndex(fills["ts"]).tz_localize(None).normalize()
    net = fills.assign(day=day).groupby(["day", "code"])["qty"].sum().unstack(fill_value=0.0)
    return net.cumsum().reindex(days).ffill().fillna(0.0).reindex(columns=cols).fillna(0.0)


def measure(
    w_ic: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    etf: pd.DataFrame,
    capital: float,
    start: str | None,
) -> dict[str, Any]:
    """One window x one capital: the futures-only book (#736 "before", window-trimmed) and the
    mixed futures + ETF book ("after"), both against the SAME pure-vector IC target."""
    lo = pd.Timestamp(start, tz="UTC") if start else pd.Timestamp(w_ic.index.min())
    w = w_ic.loc[w_ic.index >= lo]
    # every bar trimmed to the window: CAGR is annualized over len(equity), so full-history
    # bars under a sliced panel would dilute every per-year number (see README 结果)
    tb = {c: b[b["ts"] >= lo].reset_index(drop=True) for c, b in bars.items()}
    tb = {c: b for c, b in tb.items() if len(b) and c in w.columns}
    w = w[[c for c in w.columns if c in tb]]
    eb = etf[(etf["ts"] >= lo) & (etf["ts"] <= w.index.max())].reset_index(drop=True)
    ppy = 243

    before = book_e2e_check(w, tb, market=FUT, starting_balance=capital, periods_per_year=ppy)
    close = pd.DataFrame(
        {c: _naive(b.set_index("ts")["close"]) for c, b in tb.items()}
    ).sort_index()
    vec_eq = vector_equity(_naive_frame(w), close, instrument_spec(FUT).fee_bps)
    vec_cagr = float(compute_metrics(vec_eq, periods_per_year=ppy).cagr)
    assert abs(vec_cagr - before.vector_cagr) < 1e-9, (vec_cagr, before.vector_cagr)

    etf_close = _naive(eb.set_index("ts")["close"]).reindex(close.index).ffill()
    mixed, planned = residual_panel(_naive_frame(w), close, etf_close, capital)
    markets = {**dict.fromkeys(w.columns, FUT), ETF: STK}
    after = book_e2e_check(
        mixed, {**tb, ETF: eb}, market=markets, starting_balance=capital, periods_per_year=ppy
    )
    fills = after.book.fills
    eq = _naive(after.book.equity)
    # post-hoc CNY 5 min commission on every ETF fill (qs-qhxw: engine charges only bps)
    ef = fills[fills["code"] == ETF]
    notional_etf = (ef["qty"] * ef["px"]).abs()
    extra = (MIN_FEE_CNY - notional_etf * instrument_spec(STK).fee_bps / 1e4).clip(lower=0.0)
    ex_day = pd.DatetimeIndex(ef["ts"]).tz_localize(None).normalize()
    extra_cum = extra.groupby(ex_day).sum().reindex(eq.index).fillna(0.0).cumsum()
    eq_floor = eq - extra_cum
    cagr_floor = float(compute_metrics(eq_floor, periods_per_year=ppy).cagr)

    vec = vec_eq.reindex(eq.index).ffill()

    def te(e: pd.Series) -> float:
        d = e.pct_change() - vec.pct_change()
        return float(d.dropna().std() * np.sqrt(ppy))

    units = _held_units(fills[fills["code"] != ETF], eq.index, close.columns)
    held = units.sum(axis=1) / instrument_spec(FUT).lot_size
    fut_frac = ((units * close.reindex(eq.index).ffill()).sum(axis=1) / eq).where(held > 0)
    etf_qty = _held_units(ef, eq.index, pd.Index([ETF]))[ETF]
    etf_frac = etf_qty * etf_close.reindex(eq.index).ffill() / eq
    engine_n = held.reindex(pd.DatetimeIndex(planned.index)).fillna(0.0)
    mism = int((engine_n.round(6) != planned.round(6)).sum())
    fut_notional = float((fills.loc[fills["code"] != ETF, "qty"] * fills["px"]).abs().sum())
    years = len(eq) / ppy
    before_eq = _naive(before.book.equity)
    return {
        "capital_cny": capital,
        "window": [str(eq.index.min().date()), str(eq.index.max().date())],
        "years": years,
        "vector_pure_ic_cagr": vec_cagr,
        "before_futures_only": {
            "e2e_cagr": before.e2e_cagr,
            "gap_bps": before.gap_bps,
            "te_vs_vector": te(before_eq.reindex(eq.index).ffill()),
            "n_fills": len(before.book.fills),
            "skipped": _skips(before),
        },
        "after_mixed": {
            "e2e_cagr_engine": after.e2e_cagr,
            "e2e_cagr_min_fee_floored": cagr_floor,
            "gap_bps": (cagr_floor - vec_cagr) * 1e4,
            "gap_bps_before_min_fee": (after.e2e_cagr - vec_cagr) * 1e4,
            "te_vs_vector": te(eq_floor),
            "book_e2e_internal_gap_bps_vs_mixed_vector": after.gap_bps,
            "n_fills_futures": int((fills["code"] != ETF).sum()),
            "n_fills_etf": len(ef),
            "contracts_held_min": float(held[held > 0].min()) if (held > 0).any() else 0.0,
            "contracts_held_max": float(held.max()),
            "fut_deployed_frac_mean": float(fut_frac.mean()) if fut_frac.notna().any() else 0.0,
            "etf_frac_mean": float(etf_frac.mean()),
            "etf_frac_max": float(etf_frac.max()),
            "gross_frac_mean": float((fut_frac.fillna(0.0) + etf_frac).mean()),
            "etf_min_qty": float(etf_qty.min()),
            "commission_futures_cny": fut_notional * instrument_spec(FUT).fee_bps / 1e4,
            "commission_etf_cny": float(notional_etf.sum()) * instrument_spec(STK).fee_bps / 1e4,
            "min_fee_topup_cny": float(extra.sum()),
            "min_fee_topup_bps_per_yr": float(extra.sum()) / capital / years * 1e4,
            "min_fee_bound_fills": int((extra > 0).sum()),
            "lot_truncated_notional": after.book.constraints.get("lot_truncated_notional", 0.0),
            "constraints": after.book.constraints,
            "skipped": _skips(after),
            "prepass_vs_engine_contract_mismatches": mism,
            "n_ic_rebalances": len(planned),
            "e2e_sharpe": float(compute_metrics(eq_floor, periods_per_year=ppy).sharpe),
        },
    }


def _naive_frame(w: pd.DataFrame) -> pd.DataFrame:
    w = w.copy()
    idx = pd.DatetimeIndex(w.index)
    w.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
    return w


def _skips(res: Any) -> dict[str, int]:
    s = res.book.skipped
    return {str(k): int(v) for k, v in s["reason"].value_counts().items()} if len(s) else {}


def judge(head_oos: dict[str, Any]) -> dict[str, Any]:
    a = head_oos["after_mixed"]
    checks = {
        "W1_oos_gap_within_30bps": abs(a["gap_bps"]) <= W1_GAP_BPS,
        "W2_oos_te_within_1pct": a["te_vs_vector"] <= W2_TE,
        "W3_valid": a["contracts_held_min"] >= 1
        and a["etf_min_qty"] >= 0
        and a["prepass_vs_engine_contract_mismatches"] == 0
        and bool(head_oos["etf_data_valid"]),
    }
    if not checks["W3_valid"]:
        verdict = "INVALID"
    elif checks["W1_oos_gap_within_30bps"] and checks["W2_oos_te_within_1pct"]:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    return {"verdict": verdict, "checks": checks}


def run(
    w_ic: pd.DataFrame,
    bars: dict[str, pd.DataFrame],
    etf: pd.DataFrame,
    fixes: list[dict[str, Any]],
) -> dict[str, Any]:
    out: dict[str, Any] = {"full": {}, "oos": {}}
    unfixed = [pd.Timestamp(f["date"], tz="UTC") for f in fixes if not f["fixed"]]
    for name, cap in CAPITALS.items():
        for win, start in (("full", None), ("oos", OOS_START)):
            r = measure(w_ic, bars, etf, cap, start)
            lo = pd.Timestamp(start, tz="UTC") if start else pd.Timestamp(w_ic.index.min())
            bad = [str(d.date()) for d in unfixed if lo <= d <= pd.Timestamp(w_ic.index.max())]
            r["etf_data_valid"] = not bad  # no unpatched >limit ETF bar inside the window
            r["etf_unfixed_bad_bars"] = bad
            out[win][name] = r
            b, a = r["before_futures_only"], r["after_mixed"]
            print(
                f"[{win} {name}] vec {r['vector_pure_ic_cagr']:+.4f} | before e2e "
                f"{b['e2e_cagr']:+.4f} gap {b['gap_bps']:+.1f} TE {b['te_vs_vector']:.4f} | "
                f"after e2e {a['e2e_cagr_min_fee_floored']:+.4f} gap {a['gap_bps']:+.1f} "
                f"TE {a['te_vs_vector']:.4f} etf {a['etf_frac_mean']:.3f} "
                f"mism {a['prepass_vs_engine_contract_mismatches']} skip {a['skipped']}",
                flush=True,
            )
    return out


# ---------------------------------------------------------------------------------- synthetic --
def synthetic() -> tuple[pd.DataFrame, dict[str, pd.DataFrame], pd.DataFrame]:
    """podR's synthetic ladder (8%/yr persistent discount) + an ETF that tracks the synthetic
    index total return less 0.6%/yr. Positive control: the ETF must cut TE vs the cash residual."""
    podr = _load_podr()
    ev = podr._load_eval()
    vd = ev.synthetic_variety(0.08, seed=1)
    w = podr.build_weights(ev, vd)
    bars = {c: podr._bars_from_close(vd.fut_close[c]) for c in w.columns}
    spot = _naive(vd.spot).reindex(_naive_frame(w).index).ffill()
    px = (spot / spot.iloc[0] * 7.0) * np.exp(-0.006 * np.arange(len(spot)) / 243)
    etf = pd.DataFrame(
        {
            "date": px.index,
            "open": px,
            "high": px,
            "low": px,
            "close": px,
            "adjusted_close": px,
            "volume": 1e8,
        }
    ).reset_index(drop=True)
    return w, bars, etf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    args = ap.parse_args()
    limit = float(MarketStructure.from_market(STK).price_limit_pct or 0.10)
    if args.synthetic:
        w, bars, raw = synthetic()
        etf, fixes = etf_bars(raw, limit)
        label, out_path = "exec_mixed_synthetic", HERE / "results_synthetic.json"
    else:
        if not (INPUTS / "weights.parquet").exists():
            raise SystemExit(f"no inputs at {INPUTS}: see README 跑法")
        w = pd.read_parquet(INPUTS / "weights.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        bars = {
            str(c): g.drop(columns="code").reset_index(drop=True) for c, g in long.groupby("code")
        }
        etf, fixes = etf_bars(pd.read_parquet(INPUTS / "etf_510500_eodhd.parquet"), limit)
        lo, hi = w.index.min(), w.index.max()
        fixes = [f for f in fixes if lo <= pd.Timestamp(f["date"], tz="UTC") <= hi]
        label, out_path = "exec_mixed", HERE / "results_exec_mixed.json"
    res = run(w, bars, etf, fixes)
    j = judge(res["oos"]["headline_cny_3.5m"])
    result = {
        "pod": "podW_ic_sizing",
        "ticket": "qs-2ytu.11",
        "family": FAMILY,
        "label": label,
        "verdict": j["verdict"],
        "judgement": j,
        "n_trials": N_TRIALS,
        "trial_accounting": "execution measurement on the confirmed ic_rolldown sleeve; 0 new "
        "trials (same weights/contracts/roll rule; ETF residual = integer-rounding remainder)",
        "residual_instrument": f"{STK}.{ETF} (EODHD adjusted_close = ETF total return)",
        "residual_rule": "rebalanced only on IC weight-change days; w_etf = max(0, sum w_ic - "
        "n*200*F/NAV) from a deterministic pre-pass of the engine's sizing",
        "cash_yield": 0.0,
        "min_fee": f"CNY {MIN_FEE_CNY:g} floored post-hoc per ETF fill (qs-qhxw)",
        "stamp_duty_etf": 0.0,
        "data_fixes": fixes,
        **res,
    }
    print(json.dumps(j, indent=2))
    out_path.write_text(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
