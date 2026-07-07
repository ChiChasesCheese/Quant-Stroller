"""Alpha factory — generate + web-seed a big candidate pool, screen, gate honestly, persist.

The two-stage funnel that turns "propose thousands of alphas" into an honest research
routine instead of a p-hacking machine:

  1. POOL   generator (combinatorial field/op/window + pairwise composites) UNION the
            web-scouted 2026 candidates (alpha2026_candidates.json) -> N candidates.
  2. SCREEN cheap rank-IC vs forward return; keep |IC| >= threshold. **N (the full pool,
            pre-screen) is recorded as n_candidates** so the Deflated Sharpe downstream
            pays for the entire search, not just the survivors — this is the whole point.
  3. VAULT  each screened survivor persists into quant.vault (the factor library) with
            n_candidates=N provenance -> it is now in the same queue qlib mining feeds.
  4. GATE   gate_vault_factor runs run_experiment (purged-CV / DSR with n_trials=N /
            cost / market structure) -> ledger; market="cn.stock" keeps T+1/no-short.
  5. REPORT regenerate the staged Markdown report from the ledger.

Idempotent: factor_id = af_<family>_<hash(formula)>; a factor already vaulted is not
re-saved, an exp_id already in the ledger is not re-gated. A routine re-run only advances.

    python research/alpha_factory.py --market cn.stock --ledger-root ~/workspace/zc/af_ledger \
        --vault-root ~/workspace/zc/quant/artifacts
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.formulaic import FormulaError, compile_formula
from quant.alpha.generator import generate_formulas
from quant.data.panel import ohlcv_panels
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parent.parent
SCOUTED = ROOT / "research" / "alpha2026_candidates.json"
_MARKET_APPLIES = {  # a scouted candidate's market tags -> our run markets
    "equity": {"us.stock", "cn.stock"},
    "fx": {"fx.spot"},
    "crypto": {"crypto.spot"},
    "any": {"us.stock", "cn.stock", "fx.spot", "crypto.spot"},
}
FX_MAJORS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURGBP"]
CC_TOP = ["BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD", "ADA-USD", "DOGE-USD", "LTC-USD"]


def _fid(market: str, family: str, formula: str) -> str:
    # market-specific: the SAME formula on different markets is a DIFFERENT factor
    # (its values are market-specific), so vault panels must not clobber each other.
    short = market.split(".")[0]
    slug = re.sub(r"[^a-z0-9]+", "_", family.lower()).strip("_")[:24]
    return f"af_{short}_{slug}_{hashlib.sha1(formula.encode()).hexdigest()[:8]}"


def build_pool(market: str, *, pairwise: bool = True) -> list[dict]:  # type: ignore[type-arg]
    """Generated pool UNION market-applicable web-scouted seeds, deduped by formula."""
    pool = list(generate_formulas(pairwise=pairwise))
    if SCOUTED.exists():
        for c in json.loads(SCOUTED.read_text()):
            markets = set().union(
                *(_MARKET_APPLIES.get(t, set()) for t in c.get("markets", ["any"]))
            )
            if market in markets:
                pool.append(
                    {
                        "id": c["id"],
                        "formula": c["formula_py"],
                        "family": c.get("id", "scouted"),
                        "mechanism": c.get("mechanism", ""),
                    }
                )
    seen: set[str] = set()
    out = []
    for s in pool:
        if s["formula"] in seen:
            continue
        seen.add(s["formula"])
        out.append(s)
    return out


def rank_ic(factor: pd.DataFrame, close: pd.DataFrame, fwd: int) -> float:
    """Mean daily cross-sectional rank-IC of the factor vs the ``fwd``-day forward return.
    A diagnostic (forward return is the TARGET, not a traded signal) — cheap pool filter."""
    ret = close.pct_change(fwd).shift(-fwd)  # forward return: target, not lookahead in signal
    fr, rr = factor.rank(axis=1), ret.rank(axis=1)
    ic = fr.corrwith(rr, axis=1)
    return float(ic.mean())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="cn.stock")
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--ic-threshold", type=float, default=0.015)
    ap.add_argument("--fwd", type=int, default=5, help="forward-return horizon for IC screen")
    ap.add_argument("--limit", type=int, default=None, help="cap pool (smoke)")
    ap.add_argument("--no-pairwise", action="store_true", help="single-window mechanisms only")
    args = ap.parse_args()

    since = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    codes = {"fx.spot": FX_MAJORS, "crypto.spot": CC_TOP}.get(args.market)
    panels = ohlcv_panels(args.market, since, datetime.now(tz=UTC), codes=codes)
    if "open" in panels:
        panels["open_"] = panels["open"]
    close = panels["close"]
    if close.empty or close.shape[1] < 5:
        print(f"market {args.market}: 数据不足 ({close.shape}) — 下轮补")
        return

    pool = build_pool(args.market, pairwise=not args.no_pairwise)[: args.limit]
    n_candidates = len(pool)  # DSR 为整池付费,不只为幸存者
    try:
        done = set(load_ledger(args.ledger_root).get("exp_id", []))
    except Exception:
        done = set()
    long_short = args.market != "cn.stock"
    print(
        f"factory[{args.market}]: 池 {n_candidates}(生成+网络种子),IC>={args.ic_threshold} 预筛 …",
        flush=True,
    )

    screened = 0
    for spec in pool:
        fid = _fid(args.market, spec["family"], spec["formula"])
        exp_id = fid  # market-specific fid is already unique; it IS the vault id + exp_id
        if exp_id in done:
            continue
        try:
            factor = compile_formula(spec["formula"])(panels)
        except (FormulaError, ValueError, KeyError, TypeError):  # 单条公式炸不掉整场
            continue
        ic = rank_ic(factor, close, args.fwd)
        if not np.isfinite(ic) or abs(ic) < args.ic_threshold:
            continue
        screened += 1
        long = (
            factor.rename_axis(index="datetime", columns="instrument")
            .stack()
            .rename("value")
            .reset_index()
        )
        try:
            vault.save_factor(
                long,
                vault.FactorMeta(
                    factor_id=fid,
                    name=spec["id"],
                    family=str(spec["family"])[:32],
                    source="factory",
                    recipe=spec["formula"],
                    metrics={"rank_ic": round(ic, 5)},
                    extra={"n_candidates": n_candidates, "mechanism": spec.get("mechanism", "")},
                ),
                root=args.vault_root,
                overwrite=True,
            )
            res = gate_vault_factor(
                fid,
                {"close": close},
                ledger_root=args.ledger_root,
                vault_root=args.vault_root,
                lookback=args.fwd,
                holding=21,
                long_short=long_short,
                ascending=False,
                n_trials=n_candidates,
                market=args.market,
                exp_id=exp_id,
            )
            print(f"{res.verdict:6s} {fid:32s} ic={ic:+.4f} sharpe={res.sharpe:+.2f}", flush=True)
            done.add(exp_id)
        except Exception as exc:
            print(f"FAIL {fid}: {type(exc).__name__}: {exc}")

    print(
        f"factory[{args.market}] 完成:{screened}/{n_candidates} 过 IC 预筛并入库/过闸(幂等,重跑补漏)"
    )


if __name__ == "__main__":
    main()
