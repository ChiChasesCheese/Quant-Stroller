"""Are a market's high-Sharpe factory factors DIFFERENT bets — and does combining help?

Market-agnostic and SELF-CONTAINED: it regenerates the factory pool (generator + web
seeds) and recomputes each factor's book on the market's L2 panel directly — the vault
is a cache, not a dependency, so this needs no prior factory run and can't be corrupted
by cross-market vault clobber.

The question: are the top factors low-correlated, and does a low-correlation ensemble
clear the DSR wall that kills each alone? IR = IC*sqrt(breadth) says a decorrelated
basket on a WIDE universe can, where a thin one cannot. Crypto (8 names) answered "no,
too thin"; this runs the same probe on US (~800 SP500 PIT) and CN (1840 hs300+zz500).

    cd qlib_lab && QUANT_LAKE_ROOT=~/workspace/zc/data_lake MLFLOW_ALLOW_FILE_STORE=true \
      uv run python ../research/ensemble_probe.py --market us.stock \
      --ledger-root ~/workspace/zc/af_ledger2
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.formulaic import FormulaError, compile_formula
from quant.alpha.generator import generate_formulas
from quant.data.panel import ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal

ROOT = Path(__file__).resolve().parent.parent
SCOUTED = ROOT / "research" / "alpha2026_candidates.json"
_BASKETS = {
    "fx.spot": ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURGBP"],
    "crypto.spot": [
        "BTC-USD",
        "ETH-USD",
        "SOL-USD",
        "BNB-USD",
        "XRP-USD",
        "ADA-USD",
        "DOGE-USD",
        "LTC-USD",
    ],
}
_APPLIES = {
    "equity": {"us.stock", "cn.stock"},
    "fx": {"fx.spot"},
    "crypto": {"crypto.spot"},
    "any": {"us.stock", "cn.stock", "fx.spot", "crypto.spot"},
}


def _pool(market: str) -> list[dict]:  # type: ignore[type-arg]
    import json

    pool = list(generate_formulas(pairwise=True))
    if SCOUTED.exists():
        for c in json.loads(SCOUTED.read_text()):
            mk = set().union(*(_APPLIES.get(t, set()) for t in c.get("markets", ["any"])))
            if market in mk:
                pool.append({"formula": c["formula_py"], "family": c["id"]})
    seen, out = set(), []
    for s in pool:
        if s["formula"] not in seen:
            seen.add(s["formula"])
            out.append(s)
    return out


def _book(factor: pd.DataFrame, close: pd.DataFrame, *, ls: bool) -> pd.Series:
    w = panel_signal(factor, frac=0.2, long_short=ls)({"close": close})
    ret = close.pct_change(fill_method=None).fillna(0.0)
    return (w.shift(1).fillna(0.0) * ret).sum(axis=1)


def _sharpe(r: pd.Series, ppy: int = 252) -> float:
    s = r.std()
    return float(r.mean() / s * np.sqrt(ppy)) if s > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock")
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--start", default="2010-01-01")
    args = ap.parse_args()

    ls = args.market != "cn.stock"
    since = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    panels = ohlcv_panels(args.market, since, datetime.now(tz=UTC), codes=_BASKETS.get(args.market))
    if "open" in panels:
        panels["open_"] = panels["open"]
    close = panels["close"]
    if close.empty or close.shape[1] < 5:
        print(f"{args.market}: 数据不足 ({close.shape})")
        return
    print(f"{args.market} 面板: {close.shape} (标的 {close.shape[1]} 个)", flush=True)

    pool = _pool(args.market)
    n = len(pool)
    scored = []
    for spec in pool:
        try:
            fac = compile_formula(spec["formula"])(panels)
        except (FormulaError, ValueError, KeyError, TypeError):
            continue
        bk = _book(fac, close, ls=ls)
        scored.append((_sharpe(bk), spec["family"], fac, bk))
    scored.sort(key=lambda x: x[0], reverse=True)

    picks, seen = [], set()
    for sh, fam, fac, bk in scored:
        if fam in seen:
            continue
        seen.add(fam)
        picks.append((sh, fam, fac, bk))
        if len(picks) >= args.top:
            break

    books = pd.DataFrame({f"{fam}={sh:.2f}": bk for sh, fam, _, bk in picks}).dropna(how="all")
    corr = books.corr()
    off = corr.where(~np.eye(len(corr), dtype=bool))
    print(f"\n=== {len(picks)} 因子(池 {n},in-sample Sharpe 前 {args.top} 个不同族)===")
    print(f"个体 Sharpe: {[round(sh, 2) for sh, _, _, _ in picks]}")
    print(
        f"平均成对相关 = {np.nanmean(off.to_numpy()):.3f}  中位 {np.nanmedian(off.to_numpy()):.3f}"
    )

    ens = sum(fac.rank(axis=1) for _, _, fac, _ in picks) / len(picks)
    res = run_experiment(
        panel_signal(ens, frac=0.2, long_short=ls),
        {"close": close},
        family=f"ensemble_{args.market.split('.')[0]}",
        lookback=20,
        holding=21,
        n_trials=n,  # 诚实:组件从整池 n 选出,DSR 为整搜索付费
        ledger_root=args.ledger_root,
        market=args.market,
        exp_id=f"ensemble_{args.market.split('.')[0]}_topfam",
    )
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    prob = dsr.detail.get("prob", float("nan")) if dsr else float("nan")
    print(
        f"\n=== 组合过闸({args.market})===\n{res.verdict}  组合 Sharpe(OOS 净)={res.sharpe:+.2f}  "
        f"dsr_prob={prob:.2f}  n_trials={n}"
    )
    print("解读:宽 universe + 低相关 + 组合 Sharpe 稳 + dsr_prob→0.95 才是真 lead")


if __name__ == "__main__":
    main()
