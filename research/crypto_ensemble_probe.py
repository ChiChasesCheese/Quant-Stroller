"""Are the high-Sharpe crypto factors DIFFERENT bets — and does combining them help?

The factory found crypto factors with raw Sharpe 0.8-1.36 (all REJECT: DSR haircut over
the mined pool). The user's question: what is their correlation, and does an ensemble
help? The honest logic — a low-correlation basket of alphas raises the portfolio Sharpe
AND the combine decision is few trials, so it can clear the DSR wall that kills each
factor individually (BACKLOG: "过闸门要新证据 = 更高 breadth / 正交收益源").

The skeptic's caveat this probe exists to test: crypto here is 8 names, so an L/S
quintile book is ~1-2 coins per leg. If the "different" factors are really the same
long-BTC/short-alt bet, their return correlation will be near 1 and the ensemble is a
mirage. The correlation matrix answers it.

    cd qlib_lab && QUANT_ARTIFACTS_DIR=~/workspace/zc/af_vault MLFLOW_ALLOW_FILE_STORE=true \
      uv run python ../research/crypto_ensemble_probe.py --ledger-root ~/workspace/zc/af_ledger \
      --vault-root ~/workspace/zc/af_vault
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

CC_TOP = ["BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD", "XRP-USD", "ADA-USD", "DOGE-USD", "LTC-USD"]


def _book_returns(factor: pd.DataFrame, close: pd.DataFrame) -> pd.Series:
    """The L/S quintile book's daily return: next-bar-decided weights x same-day return."""
    w = panel_signal(factor, frac=0.2, long_short=True)({"close": close})
    ret = close.pct_change(fill_method=None).fillna(0.0)
    return (w.shift(1).fillna(0.0) * ret).sum(axis=1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger-root", type=Path, required=True)
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--top", type=int, default=8, help="distinct-family top factors to combine")
    args = ap.parse_args()

    panels = ohlcv_panels(
        "crypto.spot", datetime(2018, 1, 1, tzinfo=UTC), datetime.now(tz=UTC), codes=CC_TOP
    )
    close = panels["close"]
    print(f"crypto 面板: {close.shape} (标的 {list(close.columns)})", flush=True)

    led = load_ledger(args.ledger_root)
    led["mkt"] = _markets(led)
    cr = led[led["mkt"] == "crypto.spot"].sort_values("sharpe", ascending=False)
    # one factor per family (the max-Sharpe representative) to span distinct mechanisms
    picks: list[tuple[str, str, float]] = []
    seen_fam: set[str] = set()
    for _, r in cr.iterrows():
        fam = str(r["family"])
        if fam in seen_fam:
            continue
        seen_fam.add(fam)
        fid = str(r["exp_id"]).replace("af_crypto_", "", 1)
        picks.append((fid, fam, float(r["sharpe"])))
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
        books[f"{fam}={sh:.2f}"] = _book_returns(fp, close)

    bookdf = pd.DataFrame(books).dropna(how="all")
    corr = bookdf.corr()
    print("\n=== book 收益相关矩阵(低相关才有组合价值)===")
    print(corr.round(2).to_string())
    off = corr.where(~np.eye(len(corr), dtype=bool))
    print(
        f"\n平均成对相关 = {np.nanmean(off.to_numpy()):.3f}  (中位 {np.nanmedian(off.to_numpy()):.3f})"
    )

    # equal-weight rank-average ensemble of the picked factors -> gate honestly
    ens = sum(fp.rank(axis=1) for fp in factor_panels) / len(factor_panels)
    ind_sharpe = [sh for _, _, sh in picks]
    print(
        f"\n组合 {len(factor_panels)} 个因子(rank 平均);个体 Sharpe {min(ind_sharpe):.2f}-{max(ind_sharpe):.2f}"
    )
    res = run_experiment(
        panel_signal(ens, frac=0.2, long_short=True),
        {"close": close},
        family="crypto_ensemble",
        lookback=20,
        holding=21,
        n_trials=len(cr),  # 诚实:组件是从 170 个 crypto 候选里选出来的,DSR 为整池付费
        ledger_root=args.ledger_root,
        market="crypto.spot",
        exp_id="crypto_ensemble_topfam",
    )
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    print(
        f"\n=== 组合过闸 ===\n{res.verdict}  ensemble Sharpe={res.sharpe:+.2f}  "
        f"dsr_prob={dsr.detail.get('prob', float('nan')):.2f}  (n_trials={len(cr)})"
    )
    print("\n解读:相关低+组合 Sharpe 升+dsr_prob 过 0.95 → 真 lead;否则=小universe 假象/同一赌注")


if __name__ == "__main__":
    main()
