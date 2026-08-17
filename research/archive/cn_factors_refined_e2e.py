"""Refined A-share factors — same 5 factors as cn_factors_e2e, now with the STANDARD factor
hygiene every real desk applies (not curve-fitting, just common-sense risk control), to answer
"why are the drawdowns so high?": the raw factors were unhedged SECTOR bets that crash in A-share
style rotations (2015 small-cap bubble, 2017, 2021).

Hygiene (all causal, no tuned free parameters):
  1. winsorize     — clip cross-sectional outliers (妖股) so one name can't blow up the leg
  2. industry-demean (SW L1) — strip the sector bet, the #1 drawdown source
  3. cs_zscore     — rank-standardize each date
  4. vol_target 10% — scale the book to constant risk (caps drawdown), gross capped 3x

    scripts/fornax 'python research/cn_factors_refined_e2e.py'

Industry map is CURRENT SW L1 membership (historical reclassification ignored — an approximation,
fine for de-risking). Compares raw vs refined side by side.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cn_factors_e2e as base

from quant.alpha.features import cs_zscore, winsorize
from quant.experiment.harness import run_experiment
from quant.portfolio.construction import vol_target

DATASET = base.DATASET
LEDGER = base.LEDGER
N_TRIALS = 5


def _industry_map(cols: list[str]) -> pd.Series:
    m = pd.read_parquet(DATASET / "meta" / "industry_membership_sw_l1_current.parquet")
    return m.set_index("code")["industry_code"].reindex(cols)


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
    print(f"universe {close.shape}  {idx.min().date()} -> {idx.max().date()}")

    turnover = base._valuation_panel("turnover_ratio", idx, cols).where(mask)
    roe = base._fundamental_panel("roe", idx, cols).where(mask)
    earn = base._fundamental_panel("inc_net_profit_year_on_year", idx, cols).where(mask)
    ind = _industry_map(cols)

    def clean(score: pd.DataFrame) -> pd.DataFrame:
        """winsorize -> industry-demean (SW L1) -> cross-sectional z-score. Per-date, causal."""
        s = winsorize(score, 0.02)
        st = s.T
        s = (st - st.groupby(ind).transform("mean")).T  # subtract industry mean each date
        return cs_zscore(s)

    def _ls(score: pd.DataFrame, *, ascending: bool) -> pd.DataFrame:
        return base.monthly_ls(clean(score), ascending=ascending)

    def f_lowvol(b):
        return _ls(b["close"].pct_change(fill_method=None).rolling(20).std(), ascending=True)

    def f_reversal(b):
        return _ls(b["close"].pct_change(21, fill_method=None), ascending=True)

    def f_turnover(b):
        return _ls(turnover.reindex_like(b["close"]).rolling(20).mean(), ascending=True)

    def f_quality(b):
        return _ls(roe.reindex_like(b["close"]), ascending=False)

    def f_pead(b):
        return _ls(earn.reindex_like(b["close"]), ascending=False)

    def vt(w: pd.DataFrame, b: dict) -> pd.DataFrame:
        out = vol_target(w, b["close"].pct_change(fill_method=None), target_vol=0.10)
        gross = out.abs().sum(axis=1)
        cap = (3.0 / gross).clip(upper=1.0).fillna(1.0)  # leverage cap 3x
        return out.mul(cap, axis=0).fillna(0.0)

    factors = [
        ("cn_lowvol_ref", f_lowvol, 20),
        ("cn_reversal_ref", f_reversal, 21),
        ("cn_turnover_ref", f_turnover, 20),
        ("cn_quality_ref", f_quality, 1),
        ("cn_pead_ref", f_pead, 1),
    ]
    print(
        f"\n{'factor':<20}{'fee':>5}{'Sharpe':>9}{'MaxDD':>9}{'CAGR':>8}{'Sortino':>9}{'verdict':>9}"
    )
    print("-" * 72)
    results = {}
    for name, fn, lb in factors:
        for fee in (10.0, 20.0):
            res = run_experiment(
                fn,
                {"close": close},
                family=name,
                lookback=lb,
                holding=21,
                n_trials=N_TRIALS,
                fee_bps=fee,
                periods_per_year=252,
                construct=vt,
                ledger_root=LEDGER,
                exp_id=f"{name}_fee{int(fee)}",
            )
            m = res.detail["metrics"]
            print(
                f"{name:<20}{int(fee):>5}{res.sharpe:>9.2f}{100 * res.detail['max_dd']:>8.1f}%"
                f"{100 * m.get('cagr', float('nan')):>7.1f}%{m.get('sortino', float('nan')):>9.2f}{res.verdict:>9}"
            )
            results[(name, fee)] = res
        print("-" * 72)

    best = max((k for k in results if k[1] == 10.0), key=lambda k: results[k].sharpe)
    from quant.backtest.report import format_report

    print(f"\n=== regime detail: {best[0]} @ 10bps (vol-targeted, industry-neutral) ===")
    print(format_report(results[best]))


if __name__ == "__main__":
    main()
