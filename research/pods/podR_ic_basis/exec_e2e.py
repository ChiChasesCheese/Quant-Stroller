"""podR execution gate (qs-2ytu.4): the pre-registered long-IC roll through ``book_e2e``.

No new alpha trial. The weight panel is the EXACT pre-registered #734 roll rule
(``eval.make_signal`` on ``eval.build_bundle`` of the IC arm) -- imported, not re-implemented --
and the bars are the same dated CFFEX contracts, now read through the repo's ``cn.futures``
market (``config/markets/cn_futures.yaml`` + ``CNFuturesSource``). ``book_e2e_check`` then runs
that panel whole through ``BookNautilusEngine`` (integer contracts: lot = one contract = 200
index units) and compares it against the vectorized book on the identical fee basis.

What it measures: the *execution* gap of the traded leg (long rolled IC, fully funded, price
returns, yaml fee). The benchmark (CSI500 TR) and cash legs of the research excess series are
bookkeeping, not orders, so the gap bps carry straight onto the research excess.

Two steps because the inputs need fornax (dividend-adjusted roll rule reads ~1000 A-share price
files) while the event engine must be the repo-pinned nautilus-trader (fornax's zc env has a
different version):

    # on fornax (via scripts/pod_fleet.sh-style tmux): build + dump the inputs
    PYTHONPATH=src python research/pods/podR_ic_basis/exec_e2e.py --dump
    # locally, after rsyncing research/pods/podR_ic_basis/exec_inputs/ back
    uv run python research/pods/podR_ic_basis/exec_e2e.py
    uv run python research/pods/podR_ic_basis/exec_e2e.py --synthetic   # offline smoke
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from quant.core.instruments import instrument_spec
from quant.core.symbols import Symbol
from quant.experiment.book_e2e import book_e2e_check

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "exec_inputs"  # *.parquet is gitignored: vendor-derived, never committed
MARKET = "cn.futures"
FAMILY = "cn_index_futures_basis"

#: pre-registered capitals (README "执行闸预注册"). Headline = the propshop ceiling in CNY.
USDCNY = 7.1
CAPITALS: dict[str, float] = {
    "headline_cny_3.5m": 3_500_000.0,  # ~ $0.49M -- the deployment capital
    "engine_default_500k": 500_000.0,  # book_e2e's default unit (CNY here): < 1 contract
    "diag_cny_100m": 100_000_000.0,  # granularity-free diagnostic (not a deployment claim)
}
OOS_START = "2020-12-02"  # the research harness's first scored OOS day (#734)
WARN_GAP_BPS = 200.0  # book_e2e_check's default threshold -- unchanged


def _load_eval() -> Any:
    spec = importlib.util.spec_from_file_location("podr_eval", HERE / "eval.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(mod)
    return mod


def build_weights(ev: Any, vd: Any) -> pd.DataFrame:
    """The pre-registered IC roll: 1.0 on the held contract, decided at t's close."""
    bundle, info = ev.build_bundle(vd)
    w = ev.make_signal(info["expiry"])(bundle)
    return w.loc[:, w.abs().sum() > 0]


def _bars_from_close(close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    return pd.DataFrame(
        {"ts": c.index, "open": c, "high": c, "low": c, "close": c, "volume": 1e5}
    ).reset_index(drop=True)


# ---------------------------------------------------------------------------------- fornax dump --
def dump() -> None:
    from quant.data.sources.cn_futures_src import CNFuturesSource

    ev = _load_eval()
    data = ev.load_fornax()
    vd = data["ic_rolldown"]
    w = build_weights(ev, vd)
    src = CNFuturesSource()
    start, end = w.index.min().to_pydatetime(), w.index.max().to_pydatetime()
    frames = []
    for code in w.columns:
        b = src.fetch_bars(Symbol.parse(f"{MARKET}.{code}"), start, end)
        frames.append(b.assign(code=code))
    INPUTS.mkdir(exist_ok=True)
    w.to_parquet(INPUTS / "weights.parquet")
    pd.concat(frames, ignore_index=True).to_parquet(INPUTS / "bars.parquet")
    meta = {
        "git": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE
        ).stdout.strip(),
        "n_contracts_held": int(w.shape[1]),
        "span": [str(w.index.min().date()), str(w.index.max().date())],
        "receipts": vd.receipts,
    }
    (INPUTS / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    print(f"dumped {w.shape} weights, {len(frames)} contracts -> {INPUTS}")


# ------------------------------------------------------------------------------- local e2e run --
def _one(
    w: pd.DataFrame, bars: dict[str, pd.DataFrame], capital: float, *, fee_bps: float | None = None
) -> dict[str, Any]:
    res = book_e2e_check(
        w,
        bars,
        market=MARKET,
        starting_balance=capital,
        warn_gap_bps=WARN_GAP_BPS,
        fee_bps=fee_bps,
    )
    book = res.book
    fills = book.fills
    notional = float((fills["qty"] * fills["px"]).abs().sum()) if len(fills) else 0.0
    lot = instrument_spec(MARKET).lot_size  # one contract in index units
    contracts = (fills["qty"].abs() / lot) if len(fills) else pd.Series(dtype=float)
    eq = book.equity.copy()
    eidx = pd.DatetimeIndex(eq.index)
    eq.index = (eidx.tz_localize(None) if eidx.tz is not None else eidx).normalize()
    # end-of-day contracts held (a market order may fill in several pieces within one bar)
    # and the fraction of NAV actually deployed -- the integer-contract granularity receipt
    if len(fills):
        day = pd.DatetimeIndex(fills["ts"]).tz_localize(None).normalize()
        net = fills.assign(day=day).groupby(["day", "code"])["qty"].sum().unstack(fill_value=0.0)
        held = net.cumsum().reindex(eq.index).ffill().fillna(0.0)
        close = (
            pd.DataFrame(
                {
                    c: b.set_index(pd.DatetimeIndex(b["ts"]).tz_localize(None))["close"]
                    for c, b in bars.items()
                }
            )
            .reindex(index=eq.index, columns=held.columns)
            .ffill()
        )
        deployed = (held * close).sum(axis=1) / eq
        n_held = (held / lot).sum(axis=1)
        live = n_held > 0
        pos = n_held[live]
        dep = deployed[live]
    else:
        pos = dep = pd.Series(dtype=float)
    fee = instrument_spec(MARKET).fee_bps if fee_bps is None else fee_bps
    return {
        "capital_cny": capital,
        "capital_usd_approx": round(capital / USDCNY),
        "vector_cagr": res.vector_cagr,
        "e2e_cagr": res.e2e_cagr,
        "gap_bps": res.gap_bps,
        "verdict": res.verdict,
        "n_fills": len(fills),
        "contracts_traded": float(contracts.sum()),
        "contracts_held_min": float(pos.min()) if len(pos) else 0.0,
        "contracts_held_max": float(pos.max()) if len(pos) else 0.0,
        "deployed_frac_mean": float(dep.mean()) if len(dep) else 0.0,
        "deployed_frac_min": float(dep.min()) if len(dep) else 0.0,
        "non_lot_multiple_positions": int(((pos * lot) % lot != 0).sum()) if len(pos) else 0,
        "fee_bps": fee,
        "commission_cny": notional * fee / 1e4,
        "commission_bps_per_yr_of_capital": notional
        * fee
        / capital
        / (len(eq) / book.periods_per_year),
        "skipped": book.skipped["reason"].value_counts().to_dict() if len(book.skipped) else {},
        "constraints": book.constraints,
        "e2e_sharpe": float(book.metrics.sharpe),
        "e2e_max_dd": float(book.metrics.max_drawdown),
        "periods_per_year": book.periods_per_year,
    }


def run_e2e(w: pd.DataFrame, bars: dict[str, pd.DataFrame], label: str) -> dict[str, Any]:
    out: dict[str, Any] = {"full": {}, "oos": {}}
    for name, cap in CAPITALS.items():
        out["full"][name] = _one(w, bars, cap)
        r = out["full"][name]
        print(
            f"[{label} full {name}] vector {r['vector_cagr']:+.4f} e2e {r['e2e_cagr']:+.4f} "
            f"gap {r['gap_bps']:+.1f}bps -> {r['verdict']} fills {r['n_fills']} "
            f"held {r['contracts_held_min']:.0f}-{r['contracts_held_max']:.0f} skipped {r['skipped']}",
            flush=True,
        )
    oos = w.loc[w.index >= pd.Timestamp(OOS_START, tz=w.index.tz)]
    for name in ("headline_cny_3.5m", "diag_cny_100m"):
        out["oos"][name] = _one(oos, bars, CAPITALS[name])
        r = out["oos"][name]
        print(
            f"[{label} oos {name}] vector {r['vector_cagr']:+.4f} e2e {r['e2e_cagr']:+.4f} "
            f"gap {r['gap_bps']:+.1f}bps -> {r['verdict']}",
            flush=True,
        )
    # cost sensitivity on the SAME panel (re-evaluation, not a trial): yaml taker + slippage
    out["full_fee_plus_slippage"] = _one(w, bars, CAPITALS["headline_cny_3.5m"], fee_bps=1.5)
    return out


def judge(e2e: dict[str, Any], research_ann_excess: float | None) -> dict[str, Any]:
    head = e2e["full"]["headline_cny_3.5m"]
    oos = e2e["oos"]["headline_cny_3.5m"]
    checks = {
        "E1_gap_ok_full": head["verdict"] == "ok",
        "E2_gap_ok_oos": oos["verdict"] == "ok",
        "E3_deployable_at_headline": head["contracts_held_min"] >= 1
        and "lot" not in head["skipped"],
    }
    implied = None if research_ann_excess is None else research_ann_excess + oos["gap_bps"] / 1e4
    ok = all(checks.values())
    diag = e2e["oos"]["diag_cny_100m"]
    return {
        "execution_verdict": "PASS" if ok else "FAIL",
        "confirmed": ok,  # research gate PASSED in #734; confirmed = research AND execution
        "checks": checks,
        # report-only: promote()'s own BookCandidate execution rule (book verdict ok AND e2e
        # Sharpe >= 0); promote's honesty pre-gate needs the research OOS stream -- not re-run here
        "promote_book_rule_satisfied": head["verdict"] == "ok" and head["e2e_sharpe"] >= 0.0,
        "implied_oos_ann_excess_after_execution": implied,
        # the headline gap split: granularity (integer contracts) vs pure execution fidelity
        "oos_gap_granularity_bps": oos["gap_bps"] - diag["gap_bps"],
        "oos_gap_execution_bps": diag["gap_bps"],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true", help="fornax: build + dump inputs")
    ap.add_argument("--synthetic", action="store_true", help="offline smoke on synthetic ladder")
    args = ap.parse_args()
    if args.dump:
        dump()
        return
    if args.synthetic:
        ev = _load_eval()
        vd = ev.synthetic_variety(0.08, seed=1)
        w = build_weights(ev, vd)
        bars = {c: _bars_from_close(vd.fut_close[c]) for c in w.columns}
        e2e = run_e2e(w, bars, "synthetic")
        result = {"pod": "podR_ic_basis", "family": FAMILY, "label": "exec_synthetic", **e2e}
        result["judgement"] = judge(e2e, None)
        out = HERE / "results_exec_synthetic.json"
    else:
        if not (INPUTS / "weights.parquet").exists():
            print(f"no inputs at {INPUTS}: run --dump on fornax and rsync them back")
            return
        w = pd.read_parquet(INPUTS / "weights.parquet")
        long = pd.read_parquet(INPUTS / "bars.parquet")
        bars = {
            str(c): g.drop(columns="code").reset_index(drop=True) for c, g in long.groupby("code")
        }
        meta = json.loads((INPUTS / "meta.json").read_text())
        research = json.loads((HERE / "results_cn_index_futures.json").read_text())
        ann_ex = float(research["headline"]["ann_excess_oos"])
        e2e = run_e2e(w, bars, "cn_futures")
        result = {
            "pod": "podR_ic_basis",
            "ticket": "qs-2ytu.4",
            "family": FAMILY,
            "label": "exec_e2e",
            "market": MARKET,
            "n_trials": 2,
            "trial_accounting": "execution measurement of the pre-registered ic_rolldown arm; "
            "no new trial (same weights, same contracts, same roll rule)",
            "inputs_meta": meta,
            "research_headline": {
                "sharpe_5f_oos": research["headline"]["sharpe_5f_oos"],
                "ann_excess_oos": ann_ex,
            },
            **e2e,
        }
        j = judge(e2e, ann_ex)
        result["judgement"] = j
        # research gate PASSED in #734; this file carries the execution half only
        result["verdict"] = "CONFIRMED" if j["confirmed"] else "NOT_CONFIRMED"
        out = HERE / "results_exec_e2e.json"
    print(json.dumps(result["judgement"], indent=2))
    out.write_text(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
