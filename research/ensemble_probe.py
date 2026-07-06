"""Are a market's high-Sharpe factory factors DIFFERENT bets — and does combining help?

Market-agnostic. The factory mines factors per market; each fails the DSR individually
(charged for the whole search). The question: are the top ones low-correlated, and does
a low-correlation ensemble clear the DSR wall that kills each alone? The honest logic —
IR = IC*sqrt(breadth) — says a decorrelated basket on a WIDE universe can, where a thin one
cannot. Crypto (8 names) already answered "no, too thin"; this runs the same probe on
US (~1900 SP500 PIT) and CN (1840 hs300+zz500) where breadth is real.

    cd qlib_lab && QUANT_LAKE_ROOT=~/workspace/zc/data_lake QUANT_ARTIFACTS_DIR=~/workspace/zc/af_vault \
      MLFLOW_ALLOW_FILE_STORE=true uv run python ../research/ensemble_probe.py \
      --market us.stock --ledger-root ~/workspace/zc/af_ledger --vault-root ~/workspace/zc/af_vault
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant import vault
from quant.data.panel import ohlcv_panels
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import load_ledger
from quant.experiment.report import _markets
from quant.experiment.vault_gate import panel_signal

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


def _book_returns(factor: pd.DataFrame, close: pd.DataFrame, *, long_short: bool) -> pd.Series:
    w = panel_signal(factor, frac=0.2, long_short=long_short)({"close": close})
    ret = close.pct_change(fill_method=None).fillna(0.0)
    return (w.shift(1).fillna(0.0) * ret).sum(axis=1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock")
    ap.add_argument("--ledger-root", type=Path, required=True)
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--top", type=int, default=10, help="distinct-family top factors to combine")
    ap.add_argument("--start", default="2010-01-01")
    args = ap.parse_args()

    long_short = args.market != "cn.stock"  # A股无单票做空
    since = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    panels = ohlcv_panels(args.market, since, datetime.now(tz=UTC), codes=_BASKETS.get(args.market))
    close = panels["close"]
    if close.empty or close.shape[1] < 5:
        print(f"{args.market}: 数据不足 ({close.shape})")
        return
    print(f"{args.market} 面板: {close.shape} (标的 {close.shape[1]} 个)", flush=True)

    led = load_ledger(args.ledger_root)
    led["mkt"] = _markets(led)
    sub = led[led["mkt"] == args.market].sort_values("sharpe", ascending=False)
    # only factory (af_*) rows have vaulted factor panels; sweep (a26_*) rows are
    # ledger-only, so they can't be reloaded to combine.
    sub = sub[sub["exp_id"].astype(str).str.startswith("af_")]
    if sub.empty:
        print(f"{args.market}: ledger 无 factory(af_)判决 — 先让 factory 跑完这市场")
        return
    short = args.market.split(".")[0]
    picks: list[tuple[str, str, float]] = []
    seen: set[str] = set()
    for _, r in sub.iterrows():
        fam = str(r["family"])
        if fam in seen:
            continue
        seen.add(fam)
        picks.append((str(r["exp_id"]), fam, float(r["sharpe"])))  # exp_id IS the vault fid
        if len(picks) >= args.top:
            break

    books: dict[str, pd.Series] = {}
    factor_panels = []
    for fid, fam, sh in picks:
        try:
            fp = vault.load_factor_panel(fid, root=args.vault_root).reindex(
                index=close.index, columns=close.columns
            )
        except Exception as exc:
            print(f"  (skip {fid}: {exc})")
            continue
        factor_panels.append(fp)
        books[f"{fam}={sh:.2f}"] = _book_returns(fp, close, long_short=long_short)

    if len(factor_panels) < 2:
        print("可用因子 < 2,无法组合")
        return
    bookdf = pd.DataFrame(books).dropna(how="all")
    corr = bookdf.corr()
    off = corr.where(~np.eye(len(corr), dtype=bool))
    print(f"\n=== {len(factor_panels)} 因子 book 收益相关 ===")
    print(
        f"平均成对相关 = {np.nanmean(off.to_numpy()):.3f}  中位 {np.nanmedian(off.to_numpy()):.3f}"
    )

    ens = sum(fp.rank(axis=1) for fp in factor_panels) / len(factor_panels)
    ind = [sh for _, _, sh in picks[: len(factor_panels)]]
    res = run_experiment(
        panel_signal(ens, frac=0.2, long_short=long_short),
        {"close": close},
        family=f"ensemble_{short}",
        lookback=20,
        holding=21,
        n_trials=len(sub),  # 诚实:组件从整市场池选出,DSR 为整池付费
        ledger_root=args.ledger_root,
        market=args.market,
        exp_id=f"ensemble_{short}_topfam",
    )
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    prob = dsr.detail.get("prob", float("nan")) if dsr else float("nan")
    print(
        f"\n=== 组合过闸({args.market})===\n{res.verdict}  组合 Sharpe={res.sharpe:+.2f}  "
        f"个体 {min(ind):.2f}-{max(ind):.2f}  dsr_prob={prob:.2f}  n_trials={len(sub)}"
    )
    print("解读:宽 universe + 低相关 + 组合 Sharpe 稳 + dsr_prob→0.95 才是真 lead")


if __name__ == "__main__":
    main()
