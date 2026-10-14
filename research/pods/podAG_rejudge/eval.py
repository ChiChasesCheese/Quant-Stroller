"""Pod AG — zero-trial re-judgement of podS (#732) and podI2 (#729) under the BookNautilusEngine
fixes for qs-m7rp (orders past 100/s silently DENIED) and qs-qhxw (CNY 5 min commission ignored),
both landed in #745 (qs-2ytu.19).

Pre-registration: ``README.md`` (committed before the fornax run). This script re-runs ONLY the
pre-registered Nautilus execution arms of the two pods on the current engine — same books, same
params, same windows, same capital, same cost accounting — by importing their ``eval.py`` modules
(never editing them), and re-applies their own judging code:

* podS (headline first): 2 books x 4 band widths through ``podS.nautilus_view`` + ``podS.judge_book``
  (D1 drag cut / D2 net CAGR / D3 TE vs B0). podS charged the CNY 5 floor POST HOC on every fill by
  design, so the engine runs with ``min_fee=0`` here — the floor is charged exactly once, as
  pre-registered; the only engine change that reaches podS's numbers is the qs-m7rp fix.
* podI2: ``podI2.execution_gate`` (A1 cheap500 screen + basket, OOS half, CNY 3.6M, floored
  central fee) judged on E1 (screen book_e2e gap) and E2 (paired e2e excess CAGR > 0). The judged
  run is the SAME call on current main (yaml ``min_fee`` charged in-engine + m7rp fix). A
  ``min_fee=0`` decomposition run (m7rp only) is reported, not judged.

No ``run_experiment`` call, no ledger rows, 0 new trials: the research-gate (DSR) verdicts of both
pods are unchanged by construction and carried over from their committed results JSON.

``--synthetic`` runs both pods' own offline smoke panels. Without ``--pod`` the two pods run as two
parallel subprocesses and their partial JSONs are merged into ``results.json``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ pre-registered configuration ---
HERE = Path(__file__).resolve().parent
PODS_DIR = HERE.parent
PODS_POD = "podS_mincomm_band"
PODI2_POD = "podI2_lockup_v2"
FAMILY = "cn_zz1000_futures_hedge"  # podS's family (headline re-judgement); no new trials charged
PODI2_FAMILY = "cn_lockup_supply"
N_TRIALS_NEW = 0  # re-evaluation of already-charged configs on a fixed engine
PODS_ENGINE_MIN_FEE = (
    0.0  # podS charges the floor post hoc per fill -> engine must not charge it too
)
PODI2_VARIANTS: dict[str, float | None] = {
    "current_main": None,  # judged: the identical book_e2e_check call, yaml min_fee in-engine
    "m7rp_only_min_fee0": 0.0,  # reported, not judged: isolates the denial fix
}
PODI2_JUDGED = "current_main"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@contextmanager
def engine_min_fee(min_fee: float | None) -> Iterator[None]:
    """Route every ``book_e2e_check`` call made inside the block through a ``BookNautilusEngine``
    built exactly like ``book_e2e_check``'s own default (``starting_balance``, ``commission_bps=
    fee_bps``, ``risk``) plus an explicit ``min_fee``. ``None`` = untouched current main.

    Both pods import ``book_e2e_check`` from ``quant.experiment.book_e2e`` at call time, so swapping
    the module attribute reaches them without editing their eval.py."""
    if min_fee is None:
        yield
        return
    import quant.experiment.book_e2e as be
    from quant.backtest.book_engine import BookNautilusEngine

    orig = be.book_e2e_check

    def wrapped(weights: pd.DataFrame, bars: dict[str, pd.DataFrame], **kw: Any) -> Any:
        if kw.get("engine") is None:
            kw["engine"] = BookNautilusEngine(
                starting_balance=kw.get("starting_balance", 500_000.0),
                commission_bps=kw.get("fee_bps"),
                min_fee=min_fee,
                risk=kw.get("risk"),
            )
        return orig(weights, bars, **kw)

    be.book_e2e_check = wrapped  # type: ignore[assignment]
    try:
        yield
    finally:
        be.book_e2e_check = orig  # type: ignore[assignment]


def denied(skipped_by_reason: dict[str, int] | None) -> int:
    return int(sum(v for k, v in (skipped_by_reason or {}).items() if "denied" in k))


def _old(pod: str, label: str) -> dict[str, Any]:
    p = PODS_DIR / pod / f"results_{label}.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ------------------------------------------------------------------------------------- podS ---
def rerun_pods(synthetic: bool) -> dict[str, Any]:
    ps = _load("podS_eval", PODS_DIR / PODS_POD / "eval.py")
    label = "synthetic" if synthetic else "zz1000"
    data = ps._synthetic() if synthetic else ps._load_fornax()
    n_cheap = 60 if synthetic else ps.N_CHEAP
    capital = 7_200.0 * n_cheap if synthetic else ps.CAPITAL_CNY
    close, bundle, oos_start = ps._prepare(data)
    print(f"[podS] panel {close.shape} OOS from {pd.Timestamp(oos_start).date()}", flush=True)

    def sleeve(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return ps.sleeve_weights(  # type: ignore[no-any-return]
            b["score"], b["raw_close"], None,
            frac=ps.FRAC, gross=ps.GROSS, hold=ps.HOLD, capital=capital, lot=ps.LOT,
        )  # fmt: skip

    def cheap(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        return ps._hold(  # type: ignore[no-any-return]
            ps._equal_weight(ps._cheap_basket(b["raw_close"], live, n_cheap)),
            b["close"],
            monthly=True,
        )

    books: dict[str, Callable[[dict[str, pd.DataFrame]], pd.DataFrame]] = {
        "sleeve": sleeve,
        "cheap500": cheap,
    }
    new: dict[str, Any] = {}
    with engine_min_fee(PODS_ENGINE_MIN_FEE):
        for book, fn in books.items():
            target = fn(bundle)
            active = [c for c in target.columns if (target.loc[oos_start:, c].abs() > 0).any()]
            bars = ps._e2e_bars(data["ohlcv"], active, pd.Timestamp(oos_start).tz_localize("UTC"))
            arms: dict[str, dict[str, Any]] = {}
            for arm, band in ps.BANDS.items():
                hook = ps.compose_constructs(
                    ps.limit_aware_construct(ps.MARKET), ps.no_trade_band(band)
                )
                w = hook(target, bundle).loc[oos_start:]
                print(f"[podS {book}/{arm}] nautilus ({len(bars)} instruments)", flush=True)
                n = ps.nautilus_view(w, bars, capital=capital)
                n["denied"] = denied(n["skipped_by_reason"])
                print(
                    f"  fills={n['fills']} denied={n['denied']} drag={n['min_fee_drag_bps_yr']:.1f} "
                    f"netCAGR={n['e2e_cagr_net_min_fee']:+.4%} ({n['seconds']}s)",
                    flush=True,
                )
                arms[arm] = {"band": band, "nautilus": n}
            base_r = arms["B0"]["nautilus"]["_net_returns"]
            for rec in arms.values():
                r = rec["nautilus"].pop("_net_returns")
                d = (r - base_r.reindex(r.index)).dropna()
                rec["nautilus"]["te_vs_B0"] = (
                    float(d.std() * np.sqrt(ps.PPY)) if len(d) > 2 else 0.0
                )
            new[book] = {
                "n_instruments_e2e": len(bars),
                "arms": arms,
                "judgement": ps.judge_book(arms),
            }

    old = _old(PODS_POD, label).get("books", {})
    compare: dict[str, Any] = {}
    keys = ("fills", "min_fee_drag_bps_yr", "e2e_cagr_net_min_fee", "te_vs_B0", "gap_bps")
    for book, rec in new.items():
        ob = old.get(book, {})
        rows: dict[str, Any] = {}
        for arm, a in rec["arms"].items():
            o = ob.get("arms", {}).get(arm, {}).get("nautilus", {})
            n = a["nautilus"]
            rows[arm] = {k: {"old": o.get(k), "new": n.get(k)} for k in keys} | {
                "denied": {"old": denied(o.get("skipped_by_reason")), "new": n["denied"]}
            }
            if arm != "B0":
                oc = ob.get("judgement", {}).get("criteria", {}).get(arm, {})
                nc = rec["judgement"]["criteria"][arm]
                for c in ("D1_drag_cut", "D2_net_cagr_vs_B0", "D3_te_vs_B0", "pass"):
                    ov, nv = oc.get(c), nc[c]
                    rows[arm][c] = {
                        "old": ov,
                        "new": nv,
                        "flipped": None
                        if ov is None
                        else (ov["pass"] != nv["pass"] if isinstance(nv, dict) else ov != nv),
                    }
        compare[book] = {
            "arms": rows,
            "verdict": {
                "old": ob.get("judgement", {}).get("verdict"),
                "new": rec["judgement"]["verdict"],
            },
            "death_cause": {
                "old": ob.get("judgement", {}).get("death_cause"),
                "new": rec["judgement"]["death_cause"],
            },
            "adopted_band": {
                "old": ob.get("judgement", {}).get("adopted_band"),
                "new": rec["judgement"]["adopted_band"],
            },
        }
    head = new[ps.HEADLINE_BOOK]["judgement"]
    old_head = old.get(ps.HEADLINE_BOOK, {}).get("judgement", {})
    return {
        "pod": PODS_POD,
        "family": ps.FAMILY,
        "label": label,
        "engine_min_fee": PODS_ENGINE_MIN_FEE,
        "capital_cny": capital,
        "oos_start": str(pd.Timestamp(oos_start).date()),
        "verdict_old": old_head.get("verdict"),
        "verdict_new": head["verdict"],
        "death_cause_old": old_head.get("death_cause"),
        "death_cause_new": head["death_cause"],
        "verdict_flipped": old_head.get("verdict") not in (None, head["verdict"]),
        "books": new,
        "old_vs_new": compare,
    }


# ------------------------------------------------------------------------------------ podI2 ---
def rerun_podi2(synthetic: bool) -> dict[str, Any]:
    pi2 = _load("podI2_eval", PODS_DIR / PODI2_POD / "eval.py")
    label = "synthetic" if synthetic else "zz1000"
    if synthetic:
        panels, ohlcv, locked = pi2._load_synthetic()
        n_basket = 40
    else:
        panels, ohlcv, locked = pi2._load_fornax()
        n_basket = pi2.N_BASKET
    capital_cny = pi2.CAPITAL_USD * pi2.USDCNY
    ticket_cny = capital_cny / pi2.N_BASKET
    capital_book = ticket_cny * n_basket
    fee = float(
        pi2.resolve_fee_bps(
            None, market=pi2.MARKET, scenario=pi2.COST_SCENARIO, notional=ticket_cny
        )
    )
    ppy = pi2.daily_periods_per_year("XSHG")
    close = panels["close"]
    codes = list(close.columns)
    dates = pd.DatetimeIndex(close.index)
    events = pi2._align_codes(
        pi2.lockup_events(locked, prefer=pi2.RATE_PREF, winsor=pi2.RATE_WINSOR), codes
    )
    unlock = pi2.unlock_matrix(events, dates, codes)
    bundle: dict[str, pd.DataFrame] = {
        **panels,
        "pressure_ahead": pi2.window_pressure(unlock, window=pi2.AHEAD_WINDOW, direction="ahead"),
        "pressure_pre": pi2.window_pressure(unlock, window=pi2.PRE_WINDOW, direction="ahead"),
    }
    print(f"[podI2] events {len(events)}; fee {fee:.3f} bps", flush=True)

    runs: dict[str, Any] = {}
    for tag, mf in PODI2_VARIANTS.items():
        print(f"[podI2 {tag}] execution gate (engine min_fee={mf})", flush=True)
        with engine_min_fee(mf):
            e2e = pi2.execution_gate(
                bundle,
                ohlcv,
                arm="cheap500",
                n_basket=n_basket,
                ticket_cny=ticket_cny,
                capital_cny=capital_book,
                fee_bps=fee,
                ppy=ppy,
            )
        for side in ("screen", "basket"):
            e2e[side]["denied"] = denied(e2e[side]["skipped_by_reason"])
        e2e["criteria"] = _podi2_criteria(e2e, pi2.E1_WARN_GAP_BPS)
        runs[tag] = e2e

    old = _old(PODI2_POD, label)
    oe = old.get("execution", {})
    judged = runs[PODI2_JUDGED]
    compare: dict[str, Any] = {}
    for side in ("screen", "basket"):
        o, n = oe.get(side, {}), judged[side]
        compare[side] = {
            k: {"old": o.get(k), "new": n.get(k)}
            for k in ("vector_cagr", "e2e_cagr", "gap_bps", "verdict", "fills", "e2e_sharpe")
        } | {"denied": {"old": denied(o.get("skipped_by_reason")), "new": n["denied"]}}
    compare["paired"] = {
        k: {"old": oe.get("paired", {}).get(k), "new": judged["paired"][k]}
        for k in ("vector_excess_cagr", "e2e_excess_cagr", "e2e_excess_sharpe", "retention")
    }
    old_crit = old.get("criteria", {})
    crit_cmp: dict[str, Any] = {}
    for name, c in judged["criteria"].items():
        ov = old_crit.get(name, {}).get("pass")
        crit_cmp[name] = {
            "old": ov,
            "new": c["pass"],
            "flipped": None if ov is None else ov != c["pass"],
            "detail_new": c["detail"],
        }
    e_ok = all(c["pass"] for c in judged["criteria"].values())
    research_gate = old.get("research_gate")
    new_verdict = (
        "CONFIRMED" if research_gate == "PASS" and e_ok else "REJECT"
    )  # R1-R5 unchanged by construction (0 new trials, no run_experiment)
    return {
        "pod": PODI2_POD,
        "family": pi2.FAMILY,
        "label": label,
        "fee_bps_floored_central": fee,
        "capital_cny": capital_book,
        "judged_variant": PODI2_JUDGED,
        "research_gate_carried": research_gate,
        "research_death_cause_carried": old.get("death_cause"),
        "execution_gate_old": old.get("execution_gate"),
        "execution_gate_new": "PASS" if e_ok else "FAIL",
        "verdict_old": old.get("verdict"),
        "verdict_new": new_verdict,
        "verdict_flipped": old.get("verdict") not in (None, new_verdict),
        "criteria_old_vs_new": crit_cmp,
        "old_vs_new": compare,
        "runs": runs,
    }


def _podi2_criteria(e2e: dict[str, Any], warn_gap_bps: float) -> dict[str, Any]:
    """podI2's E1/E2, the same expressions as ``podI2.judge``'s execution list."""
    return {
        "E1_book_e2e_gap": {
            "pass": e2e["screen"]["verdict"] == "ok",
            "detail": f"screen book gap {e2e['screen']['gap_bps']:+.1f} bps/yr "
            f"(|gap| <= {warn_gap_bps:.0f}) [PROVISIONAL: vector-vs-Nautilus]",
        },
        "E2_paired_e2e_excess": {
            "pass": bool(e2e["paired"]["e2e_excess_cagr"] > 0),
            "detail": f"e2e excess CAGR {e2e['paired']['e2e_excess_cagr']:+.4%} "
            f"(vector {e2e['paired']['vector_excess_cagr']:+.4%})",
        },
    }


# ---------------------------------------------------------------------------------------- main ---
RUNNERS: dict[str, Callable[[bool], dict[str, Any]]] = {"podS": rerun_pods, "podI2": rerun_podi2}


def _git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=HERE,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _partial(pod: str, label: str) -> Path:
    return HERE / f"partial_{pod}_{label}.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="both pods' offline smoke panels")
    ap.add_argument("--pod", choices=sorted(RUNNERS), help="run one pod (default: both, parallel)")
    args = ap.parse_args()
    label = "synthetic" if args.synthetic else "zz1000"

    if args.pod:
        t0 = time.perf_counter()
        res = RUNNERS[args.pod](args.synthetic)
        res["seconds"] = round(time.perf_counter() - t0, 1)
        _partial(args.pod, label).write_text(json.dumps(res, indent=2, default=str))
        print(f"wrote {_partial(args.pod, label)}", flush=True)
        return

    for pod in RUNNERS:
        _partial(pod, label).unlink(missing_ok=True)
    procs = {
        pod: subprocess.Popen(
            [sys.executable, __file__, "--pod", pod] + (["--synthetic"] if args.synthetic else []),
            env=os.environ.copy(),
        )
        for pod in RUNNERS
    }
    codes = {pod: p.wait() for pod, p in procs.items()}
    parts = {
        pod: json.loads(_partial(pod, label).read_text())
        for pod in RUNNERS
        if _partial(pod, label).exists()
    }
    flipped = [p for p, r in parts.items() if r.get("verdict_flipped")]
    result: dict[str, Any] = {
        "pod": "podAG_rejudge",
        "ticket": "qs-2ytu.19",
        "family": FAMILY,
        "families": {"podS": FAMILY, "podI2": PODI2_FAMILY},
        "label": label,
        "verdict": ("FLIPPED: " + ", ".join(flipped)) if flipped else "UNCHANGED",
        "verdict_podS": parts.get("podS", {}).get("verdict_new"),
        "verdict_podI2": parts.get("podI2", {}).get("verdict_new"),
        "n_trials": N_TRIALS_NEW,
        "trial_accounting": (
            "0 new trials: re-evaluation of already-charged pre-registered execution arms on a "
            "fixed engine; no run_experiment call, no ledger rows; research-gate (DSR) verdicts "
            "carried over unchanged"
        ),
        "exit_codes": codes,
        "engine_commit": _git_head(),
        "caveat": (
            "Decision numbers require an engine with both #745 (qs-m7rp/qs-qhxw) and #755 "
            "(podAF, qs-2ytu.18: one NAV snapshot per rebalance in _BookReplay); see engine_commit."
        ),
        "pods": parts,
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(
        json.dumps({k: result[k] for k in ("verdict", "verdict_podS", "verdict_podI2")}, indent=2)
    )
    print(f"wrote {out}")
    if any(codes.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
