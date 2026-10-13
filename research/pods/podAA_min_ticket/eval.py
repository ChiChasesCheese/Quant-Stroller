"""Pod AA — order-level min-ticket rule at the execution seam (qs-2ytu.10; qs-qhxw fixed first).

Pre-registration: ``README.md`` (committed before any fornax run). Execution-side measurement of
the CNY 5 per-order commission floor on podS's two CN books (cheap500 — headline — and the zz1000
sleeve) under three share-space order rules (``quant.portfolio.sizing.OrderRule``: ``B0`` identity,
``L1`` skip resizes of <= 1 lot, ``T10k`` skip resizes below CNY 10k), measured by the execution gate
itself (``BookNautilusEngine`` now charges the floor, qs-qhxw) and by its close-fill twin
(``quant.backtest.book_engine.share_ledger``). The sleeve arms also go through ``run_experiment``
with ``share_ledger_construct`` (family ``cn_zz1000_futures_hedge``, ``n_trials=16``,
``use_ledger_trials=False``).

``--synthetic`` runs an offline random-walk smoke (positive control: ``B0`` must show floor drag that
``L1`` cuts, and the twin must agree with Nautilus). Without it the script needs fornax's
``~/dataset`` + the zz1000 score cache (podS's loader, imported).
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

from quant.backtest.book_engine import (
    BookNautilusEngine,
    enforce_by_market,
    markets_by_code,
    naive_panel,
    share_ledger,
    share_ledger_construct,
)
from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_profile
from quant.core.market_structure import MarketStructure
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.book_e2e import book_e2e_check
from quant.experiment.harness import run_experiment
from quant.portfolio.sizing import OrderRule

HERE = Path(__file__).resolve().parent


def _load_pod(name: str, alias: str) -> Any:
    spec = importlib.util.spec_from_file_location(alias, HERE.parent / name / "eval.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load_pod("podS_mincomm_band", "podS_eval")  # podS's loader + book builders, reused verbatim

# ------------------------------------------------------------------ pre-registered configuration ---
FAMILY = "cn_zz1000_futures_hedge"  # the sleeve's family; rule arms are its execution variants
BENCH_FAMILY = "cn_ew_bench"  # cheap500 = podI2's benchmark basket (execution-side only here)
MARKET = "cn.stock"
COST_SCENARIO = "central"
CAPITAL_CNY = 500_000.0 * 7.2  # propshop ceiling $0.5M
LOT = 100.0
PPY = 243
N_FOLDS = 5
HOLD, FRAC, GROSS = 21, 0.1, 0.95  # frozen zz1000 sleeve (podP README)
N_CHEAP = 500
ARMS: dict[str, OrderRule] = {
    "B0": OrderRule(),
    "L1": OrderRule(band_lots=1.0),
    "T10k": OrderRule(min_ticket=10_000.0),
}
ARM_ORDER = ("L1", "T10k")  # least intervention first = the pre-specified tie-break
N_TRIALS_INHERITED = 14  # cn_zz1000_futures_hedge after podS
N_TRIALS_NEW = 2  # L1, T10k (B0 = the family's existing long_only config, re-evaluated)
N_TRIALS = N_TRIALS_INHERITED + N_TRIALS_NEW  # 16
P1_MIN_DRAG_CUT = 0.50
P2_MAX_TE = 0.01
P3_MAX_GAP_BPS = 10.0
HEADLINE_BOOK = "cheap500"
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows

SCEN = cost_profile(MARKET).scenario(COST_SCENARIO)
FEE_BPS = SCEN.fee_bps  # 5.0: the fee leg the floor applies to (charged in-engine, qs-qhxw)
OTHER_BPS = SCEN.spread_bps + SCEN.impact_bps  # 16.1: proportional legs, charged per fill notional
PROP_BPS = SCEN.total_bps  # 21.1: what the research gate charges (VectorEngine, no floor)
MIN_FEE = SCEN.min_fee  # 5.0 CNY / order
LIMIT = MarketStructure.from_market(MARKET).price_limit_pct


# --------------------------------------------------------------------------- order statistics ---
def order_notional(fills: pd.DataFrame) -> np.ndarray:
    """One notional per ORDER (fills of one Nautilus order summed; the floor is per order)."""
    if not len(fills):
        return np.zeros(0)
    n = fills["qty"].abs() * fills["px"]
    if "order" in fills.columns:
        n = n.groupby(fills["order"].astype(str)).sum()
    return n.to_numpy(dtype=float)


def order_stats(fills: pd.DataFrame, equity: pd.Series) -> dict[str, float]:
    """Min-fee drag = sum over orders of what the floor adds on top of ``FEE_BPS`` (podS's
    definition), as bps/yr of mean NAV; plus the order anatomy."""
    n = order_notional(fills)
    n = n[n > 1.0]
    years = max(1e-9, (equity.index[-1] - equity.index[0]).days / 365.25)
    denom = max(float(equity.mean()), 1e-9) * years
    resid = np.maximum(0.0, MIN_FEE - FEE_BPS / 1e4 * n)
    return {
        "orders": len(n),
        "orders_per_year": len(n) / years,
        "median_order_cny": float(np.median(n)) if len(n) else float("nan"),
        "share_below_floor": float(np.mean(FEE_BPS / 1e4 * n < MIN_FEE)) if len(n) else 0.0,
        "min_fee_drag_bps_yr": float(resid.sum() / denom * 1e4),
        "fee_incl_floor_bps_yr": float(np.maximum(MIN_FEE, FEE_BPS / 1e4 * n).sum() / denom * 1e4),
        "traded_notional_per_year_x_nav": float(n.sum() / denom),
    }


def _net_equity(equity: pd.Series, fills: pd.DataFrame) -> pd.Series:
    """``equity`` (fee + floor already charged) minus the cumulative spread+impact legs."""
    cost = pd.Series(0.0, index=equity.index)
    if len(fills):
        ts = pd.DatetimeIndex(pd.to_datetime(fills["ts"]))
        eidx = pd.DatetimeIndex(equity.index)
        if (ts.tz is None) != (eidx.tz is None):
            ts = ts.tz_localize(None) if ts.tz is not None else ts.tz_localize("UTC")
        locs = np.clip(eidx.searchsorted(ts.to_numpy()), 0, len(equity) - 1)
        leg = (fills["qty"].abs() * fills["px"]).to_numpy(dtype=float) * OTHER_BPS / 1e4
        np.add.at(cost.to_numpy(), locs, leg)
    return equity - cost.cumsum()


def _cagr(eq: pd.Series) -> float:
    years = max(1e-9, (eq.index[-1] - eq.index[0]).days / 365.25)
    return float((eq.iloc[-1] / eq.iloc[0]) ** (1.0 / years) - 1.0)


# ------------------------------------------------------------------------- the two engine views ---
def nautilus_view(
    weights: pd.DataFrame, bars: dict[str, pd.DataFrame], rule: OrderRule, *, capital: float
) -> dict[str, Any]:
    t0 = time.perf_counter()
    engine = BookNautilusEngine(starting_balance=capital, commission_bps=FEE_BPS, order_rule=rule)
    res = book_e2e_check(
        weights,
        bars,
        market=MARKET,
        fee_bps=FEE_BPS,
        starting_balance=capital,
        periods_per_year=PPY,
        engine=engine,
    )
    eq, fills = res.book.equity, res.book.fills
    net = _net_equity(eq, fills)
    skipped = res.book.skipped
    return {
        "e2e_cagr_fee_incl_floor": float(res.e2e_cagr),
        "vector_cagr_fee_only": float(res.vector_cagr),
        "gap_bps": float(res.gap_bps),
        "net_cagr": _cagr(net),
        "net_sharpe": float(compute_metrics(net, periods_per_year=PPY).sharpe),
        "fills": len(fills),
        **order_stats(fills, eq),
        "skipped_by_reason": {str(k): int(v) for k, v in skipped["reason"].value_counts().items()}
        if len(skipped)
        else {},
        "lot_truncated_notional": float(res.book.constraints.get("lot_truncated_notional", 0.0)),
        "min_equity": float(eq.min()),
        "seconds": round(time.perf_counter() - t0, 1),
        "_net_returns": net.pct_change(fill_method=None).dropna(),
    }


def twin_view(
    weights: pd.DataFrame, bars: dict[str, pd.DataFrame], rule: OrderRule, *, capital: float
) -> dict[str, Any]:
    """The close-fill twin on exactly what the engine sees: the e2e close panel, the weights
    reindexed onto it and market-enforced (as ``BookNautilusEngine.run`` does)."""
    close = naive_panel(bars, "close")
    w = weights.reindex(index=close.index, columns=list(bars)).fillna(0.0)
    w = enforce_by_market(w, close, markets_by_code(MARKET, w.columns))
    led = share_ledger(
        w,
        close,
        starting_balance=capital,
        lot=LOT,
        commission_bps=FEE_BPS,
        min_fee=MIN_FEE,
        order_rule=rule,
        price_limit_pct=LIMIT,
    )
    return {
        "cagr_fee_incl_floor": _cagr(led.equity),
        "net_cagr": _cagr(_net_equity(led.equity, led.fills)),
        **order_stats(led.fills, led.equity),
    }


# ------------------------------------------------------------------------------- research gate ---
def research_gate(
    signal: Any, bundle: dict[str, pd.DataFrame], rule: OrderRule, exp_id: str, *, capital: float
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for tag, kw in (
        ("central", {"cost_scenario": COST_SCENARIO}),
        ("2x", {"cost_scenario": None, "fee_bps": 2 * PROP_BPS}),
    ):
        res = run_experiment(
            signal,
            bundle,
            family=FAMILY,
            stack="alpha",
            lookback=HOLD,
            holding=HOLD,
            n_trials=N_TRIALS,
            n_folds=N_FOLDS,
            periods_per_year=PPY,
            market=MARKET,
            construct=[
                S.limit_aware_construct(MARKET),
                share_ledger_construct(rule, capital=capital, market=MARKET, price_key="lot_px"),
            ],
            ledger_root=LEDGER,
            exp_id=exp_id + ("" if tag == "central" else "_2x"),
            use_ledger_trials=False,  # n_trials already carries the family's 14 + this pod's 2
            **kw,
        )
        oos: pd.Series = res.detail["oos_returns"]
        folds = res.detail["folds"]
        out[tag] = {
            "verdict": res.verdict,
            "oos_sharpe": float(res.sharpe),
            "oos_ann_return": float((1.0 + oos.mean()) ** PPY - 1.0),
            "turnover_ann": float(res.detail.get("turnover_ann", float("nan"))),
            "per_fold_sharpe": [float(s) for s in folds.sharpes],
            "fold_spans": [[str(a.date()), str(b.date())] for a, b in folds.spans],
            "worst_fold": {
                "fold": int(folds.worst_idx),
                "sharpe": float(folds.sharpes[folds.worst_idx]),
            },
            "failed_gates": [g.name for g in res.gates if g.severity.value == "fail"],
        }
    return out


# ------------------------------------------------------------------------------------- verdict ---
def judge_book(arms: dict[str, dict[str, Any]], *, judge_cut: bool) -> dict[str, Any]:
    base_n = arms["B0"]["nautilus"]["min_fee_drag_bps_yr"]
    base_gap = abs(arms["B0"]["twin"]["min_fee_drag_bps_yr"] - base_n)
    out: dict[str, Any] = {"B0_engine_gap_bps": base_gap}
    for name in ARM_ORDER:
        n = arms[name]["nautilus"]
        cut = 1.0 - n["min_fee_drag_bps_yr"] / base_n if base_n > 0 else float("nan")
        gap = abs(arms[name]["twin"]["min_fee_drag_bps_yr"] - n["min_fee_drag_bps_yr"])
        p1 = bool(cut >= P1_MIN_DRAG_CUT)
        p2 = bool(n["te_vs_B0"] <= P2_MAX_TE)
        p3 = bool(gap <= P3_MAX_GAP_BPS and base_gap <= P3_MAX_GAP_BPS)
        out[name] = {
            "P1_drag_cut": {"pass": p1, "value": cut, "judged": judge_cut},
            "P2_te_vs_B0": {"pass": p2, "value": n["te_vs_B0"]},
            "P3_engine_agreement": {"pass": p3, "arm_gap_bps": gap, "B0_gap_bps": base_gap},
            "pass": (p1 or not judge_cut) and p2 and p3,
        }
    return out


def verdict(books: dict[str, Any]) -> dict[str, Any]:
    head, sleeve = books[HEADLINE_BOOK]["judgement"], books["sleeve"]["judgement"]
    for arm in ARM_ORDER:
        if head[arm]["pass"] and sleeve[arm]["pass"]:
            return {"verdict": "PASS", "adopted_arm": arm, "death_cause": None}
    l1 = head["L1"]
    first = next(
        (k for k in ("P1_drag_cut", "P2_te_vs_B0", "P3_engine_agreement") if not l1[k]["pass"]),
        None,
    )
    if first is None:  # cheap500 L1 passed -> the sleeve failed it
        sl = sleeve["L1"]
        first = "sleeve " + next(
            k for k in ("P2_te_vs_B0", "P3_engine_agreement") if not sl[k]["pass"]
        )
        return {"verdict": "FAIL", "adopted_arm": None, "death_cause": f"L1 {first}"}
    return {"verdict": "FAIL", "adopted_arm": None, "death_cause": f"L1 cheap500 {first}"}


# ---------------------------------------------------------------------------------------- main ---
def evaluate(data: dict[str, Any], label: str, *, n_cheap: int, capital: float) -> dict[str, Any]:
    close, bundle, oos_start = S._prepare(data)
    raw = bundle["raw_close"]
    first_factor = (close / raw).bfill().iloc[0]  # adj/raw at each name's first valid row
    bundle = {**bundle, "lot_px": close / first_factor}
    idx = pd.DatetimeIndex(close.index)
    print(f"panel {close.shape} {idx[0].date()}->{idx[-1].date()} OOS from {oos_start.date()}")

    def sleeve(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return S.sleeve_weights(
            b["score"], b["raw_close"], None,
            frac=FRAC, gross=GROSS, hold=HOLD, capital=capital, lot=int(LOT),
        )  # fmt: skip

    def cheap(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        return S._hold(
            S._equal_weight(S._cheap_basket(b["raw_close"], live, n_cheap)),
            b["close"],
            monthly=True,
        )

    sample = [c for c in close.columns if close[c].notna().sum() > 30][:40]
    audits = {c: audit_bars(S._bars_frame(close[c])).to_dict() for c in sample[:5]}
    _, uni_checks = audit_universe({f"cn.stock.{c}": S._bars_frame(close[c]) for c in sample})

    out: dict[str, Any] = {}
    for book, fn in (("cheap500", cheap), ("sleeve", sleeve)):
        target = fn(bundle)
        w_all = S.limit_aware_construct(MARKET)(target, bundle).loc[oos_start:]
        active = [c for c in w_all.columns if (w_all[c].abs() > 0).any()]
        bars = S._e2e_bars(data["ohlcv"], active, pd.Timestamp(oos_start).tz_localize("UTC"))
        cols = [c for c in active if c in bars]
        w = w_all[cols]
        arms: dict[str, dict[str, Any]] = {}
        for arm, rule in ARMS.items():
            print(f"[{book}/{arm}] twin", flush=True)
            rec: dict[str, Any] = {
                "rule": rule.__dict__,
                "twin": twin_view(w, bars, rule, capital=capital),
            }
            print(f"[{book}/{arm}] nautilus ({len(cols)} instruments)", flush=True)
            rec["nautilus"] = nautilus_view(w, {c: bars[c] for c in cols}, rule, capital=capital)
            if book == "sleeve":
                print(f"[{book}/{arm}] research gate", flush=True)
                rec["research_gate"] = research_gate(
                    sleeve, bundle, rule, f"podAA_sleeve_{arm}_{label}", capital=capital
                )
            n, t = rec["nautilus"], rec["twin"]
            print(
                f"  {book}/{arm}: orders={n['orders']} median={n['median_order_cny']:.0f} "
                f"below={n['share_below_floor']:.3f} drag nautilus={n['min_fee_drag_bps_yr']:.1f} "
                f"twin={t['min_fee_drag_bps_yr']:.1f} bps/yr netCAGR={n['net_cagr']:+.4%} "
                f"({n['seconds']}s)",
                flush=True,
            )
            arms[arm] = rec
        base_r = arms["B0"]["nautilus"]["_net_returns"]
        for rec in arms.values():
            r = rec["nautilus"].pop("_net_returns")
            d = (r - base_r.reindex(r.index)).dropna()
            rec["nautilus"]["te_vs_B0"] = float(d.std() * np.sqrt(PPY)) if len(d) > 2 else 0.0
        out[book] = {
            "n_instruments_e2e": len(cols),
            "arms": arms,
            "judgement": judge_book(arms, judge_cut=book == HEADLINE_BOOK),
        }
        LEDGER.mkdir(parents=True, exist_ok=True)  # gitignored scratch: survives a crash
        (LEDGER / f"partial_{label}_{book}.json").write_text(json.dumps(out[book], default=str))
    out["_diagnostics"] = {
        "panel_shape": list(close.shape),
        "span": [str(idx[0].date()), str(idx[-1].date())],
        "oos_window": [str(oos_start.date()), str(idx[-1].date())],
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message} for c in uni_checks
        ],
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline random-walk smoke")
    args = ap.parse_args()
    if args.synthetic:
        data, label, n_cheap = S._synthetic(), "synthetic", 60
        capital = 7_200.0 * n_cheap  # keep podI2's per-name ticket on the small synthetic book
    else:
        data, label, n_cheap, capital = S._load_fornax(), "zz1000", N_CHEAP, CAPITAL_CNY
    books = evaluate(data, label, n_cheap=n_cheap, capital=capital)
    head = verdict(books)
    result: dict[str, Any] = {
        "pod": "podAA_min_ticket",
        "ticket": "qs-2ytu.10",
        "fixes": "qs-qhxw",
        "family": FAMILY,
        "market": MARKET,
        "label": label,
        **head,
        "n_trials": N_TRIALS,
        "n_trials_inherited": N_TRIALS_INHERITED,
        "n_trials_new": N_TRIALS_NEW,
        "trial_accounting": (
            f"sleeve -> family {FAMILY}: inherited k={N_TRIALS_INHERITED} (after podS) + "
            f"{N_TRIALS_NEW} rule arms (L1, T10k) = {N_TRIALS}, use_ledger_trials=False; B0 is the "
            "family's existing long_only sleeve (re-evaluation); 2x-cost reruns add none. cheap500 "
            f"-> {BENCH_FAMILY} benchmark basket, execution-side only (no run_experiment, no ledger "
            "rows): its L1/T10k arms are declared here as 2 execution variants for the PM"
        ),
        "capital_cny": capital,
        "cost": {
            "scenario": COST_SCENARIO,
            "fee_bps_in_engine": FEE_BPS,
            "min_fee_cny_in_engine": MIN_FEE,
            "spread_impact_bps_post_fill": OTHER_BPS,
            "research_gate_proportional_bps": PROP_BPS,
            "floor_binds_below_cny": MIN_FEE / (FEE_BPS / 1e4),
        },
        "criteria": {
            "P1_min_drag_cut": P1_MIN_DRAG_CUT,
            "P2_max_te": P2_MAX_TE,
            "P3_max_engine_gap_bps": P3_MAX_GAP_BPS,
            "headline_book": HEADLINE_BOOK,
            "arm_order": list(ARM_ORDER),
        },
        "books": {k: v for k, v in books.items() if not k.startswith("_")},
        "diagnostics": books["_diagnostics"],
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: result[k] for k in ("verdict", "adopted_arm", "death_cause")}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
