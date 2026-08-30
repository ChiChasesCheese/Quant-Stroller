"""PEAD done right — isolate which engineering actually HELPS the A-share lead, instead of the
blanket hygiene that hurt it (0.74 -> 0.45). Tests 5 variants of the same PEAD signal
(inc_net_profit YoY, PIT-aligned), so we answer "does common-sense engineering improve it?"
with evidence, not assertion. All monthly-rebalanced, A-share 10bps.

    scripts/fornax 'python research/cn_pead_variants_e2e.py'

Key fix vs cn_factors_refined: vol-target here only DE-levers (shrinks when hot, never levers
up a calm book), and we test winsor-only / industry-neutral / de-lever / long-only separately.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cn_factors_e2e as base

from quant.alpha.features import winsorize
from quant.experiment.harness import run_experiment
from quant.portfolio.construction import vol_target


def monthly_long(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    """Long-only top-quintile, equal weight, monthly rebalance (deployable A-share form: no short)."""
    idx = score.index
    me = base._month_end_mask(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(me):
        s = score.iloc[i].dropna()
        if len(s) < 20:
            continue
        k = max(1, int(len(s) * frac))
        row = pd.Series(0.0, index=score.columns)
        row[s.nlargest(k).index] = 1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def main() -> None:
    member = base._pit_membership()
    close = base._close_panel(list(member.columns))
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    idx, cols = close.index, list(close.columns)
    earn = base._fundamental_panel("inc_net_profit_year_on_year", idx, cols).where(mask)
    ind = (
        pd.read_parquet(base.DATASET / "meta" / "industry_membership_sw_l1_current.parquet")
        .set_index("code")["industry_code"]
        .reindex(cols)
    )
    print(f"universe {close.shape}  {idx.min().date()} -> {idx.max().date()}\n")

    def ind_demean(s):
        st = s.T
        return (st - st.groupby(ind).transform("mean")).T

    def delever_only(w, b):
        out = vol_target(w, b["close"].pct_change(fill_method=None), target_vol=0.12)
        g0, g1 = w.abs().sum(axis=1), out.abs().sum(axis=1)
        cap = (g0 / g1).clip(upper=1.0).fillna(1.0)  # only shrink, never lever up
        return out.mul(cap, axis=0).fillna(0.0)

    variants = [
        ("A raw L/S (baseline)", lambda b: base.monthly_ls(earn.reindex_like(b["close"])), None),
        (
            "B winsor only",
            lambda b: base.monthly_ls(winsorize(earn.reindex_like(b["close"]), 0.02)),
            None,
        ),
        (
            "C winsor+ind-neutral",
            lambda b: base.monthly_ls(ind_demean(winsorize(earn.reindex_like(b["close"]), 0.02))),
            None,
        ),
        (
            "D raw L/S + de-lever",
            lambda b: base.monthly_ls(earn.reindex_like(b["close"])),
            delever_only,
        ),
        ("E long-only top-Q", lambda b: monthly_long(earn.reindex_like(b["close"])), None),
    ]

    print(f"{'variant':<26}{'Sharpe':>8}{'MaxDD':>9}{'Sortino':>9}{'CAGR':>8}{'Calmar':>8}")
    print("-" * 68)
    res_all = {}
    for label, fn, ctor in variants:
        res = run_experiment(
            fn,
            {"close": close},
            family="cn_pead_var",
            lookback=1,
            holding=21,
            n_trials=5,
            fee_bps=10.0,
            periods_per_year=252,
            construct=ctor,
            ledger_root=base.LEDGER,
            exp_id=f"pead_{label[0]}",
        )
        m = res.detail["metrics"]
        print(
            f"{label:<26}{res.sharpe:>8.2f}{100 * res.detail['max_dd']:>8.1f}%"
            f"{m.get('sortino', float('nan')):>9.2f}{100 * m.get('cagr', float('nan')):>7.1f}%{m.get('calmar', float('nan')):>8.2f}"
        )
        res_all[label] = res

    best = max(res_all, key=lambda k: res_all[k].sharpe)
    from quant.backtest.report import format_report

    print(f"\n=== best variant: {best} ===")
    print(format_report(res_all[best]))


if __name__ == "__main__":
    main()
