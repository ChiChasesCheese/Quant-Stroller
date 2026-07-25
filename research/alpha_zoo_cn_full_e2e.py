"""CN full-zoo ensemble: 292 public alphas + systematic features, horizon-matched, tradeable.

The CN-vs-US comparison showed the zoo's IC is real on A-shares (0.058, 6x US) but leaks in
execution. This run attacks each leak, honestly:
  * FULL library — all computable Alpha101 + GTJA191 (quant.alpha.library via ta_cn) plus the
    systematic set; skipped specs reported.
  * HORIZON-MATCHED target — train the ridge on 5-day forward returns (weekly holding), not
    next-day (the mismatch that threw away the fast IC).
  * TRADEABLE books — long-short (academic) AND long-only top-quintile with
    MarketStructure.from_market("cn.stock") enforcement (no-short / price-limit / T+1); the
    long-only book is benchmarked as EXCESS over the equal-weight universe.
  * Gates + honesty_report on every book; mean|beta| feature importance for interpretability.

    scripts/fornax 'python research/alpha_zoo_cn_full_e2e.py'   (tmux; ~30-60 min)
    scripts/fornax 'python research/alpha_zoo_cn_full_e2e.py --n-jobs 8'  # compute_library parallel
    # per-factor zoo gate (not the ensemble) via the decoupled queue:
    #   python research/alpha_queue_run.py --market cn.stock --sources zoo --n-jobs 8 [--prefect]
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha import systematic
from quant.alpha.features import cs_zscore
from quant.alpha.library import compute_library, load_alpha101, load_alpha191
from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_ohlcv_panels
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import honesty_report
from quant.model.combine import rank_ic, rolling_ridge_betas

HOLD = 5  # weekly holding; the ridge target is the matching 5-day forward return
FEE_BPS = 10.0
N_TRIALS = 40  # honest: libraries + target-horizon + book-construction choices to date


def _clean_features(
    feats: dict[str, pd.DataFrame], member: pd.DataFrame, min_coverage: float = 0.4
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Coverage-prefilter + neutral-fill so one pathological feature can't empty the ridge.

    rolling_ridge trains only on rows where EVERY feature is finite; a single ~all-NaN zoo
    formula (long warmup / silent failure) empties that intersection and NaNs the whole score.
    Coverage is measured **relative to the PIT membership mask** (the CN panels are NaN for
    non-members by construction — full-grid coverage would misjudge every feature as ~40%).
    Survivors are cross-sectionally z-scored and neutral-filled with 0 (= the cross-sectional
    mean). Methodological cleaning, not tuning."""
    denom = float(member.to_numpy().sum())
    out: dict[str, pd.DataFrame] = {}
    dropped: list[str] = []
    for k, v in feats.items():
        cov = float((v.notna() & member).to_numpy().sum()) / denom if denom else 0.0
        if cov < min_coverage:
            dropped.append(k)
            continue
        out[k] = cs_zscore(v).fillna(0.0)
    return out, dropped


def _hold_weights(w: pd.DataFrame, h: int) -> pd.DataFrame:
    keep = pd.Series(np.arange(len(w)) % h == 0, index=w.index)
    return w.where(keep, np.nan).ffill().fillna(0.0)


def _ls_weights(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    n = score.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    short = score.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
    return (
        long.div(long.sum(axis=1).replace(0, np.nan), axis=0)
        - short.div(short.sum(axis=1).replace(0, np.nan), axis=0)
    ).fillna(0.0)


def _long_weights(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    n = score.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    return long.div(long.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _book(pnl: pd.Series, label: str) -> None:
    m = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
    g = deflated_sharpe_gate(pnl, n_trials=N_TRIALS, periods_per_year=252)
    hr = honesty_report(pnl, n_trials=N_TRIALS, periods_per_year=252)
    print(
        f"    [{label:<28}] Sharpe {m.sharpe:+.2f} | CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
        f"| MaxDD {100 * m.max_drawdown:.1f}% | skew {pnl.skew():+.1f} | DSR {g.severity.value} "
        f"| PSR {hr.psr:.2f} | signif {hr.significant}"
    )


def main() -> None:
    import argparse
    import sys

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("universe", nargs="?", default="hs300+zz500")
    ap.add_argument(
        "hold",
        nargs="?",
        type=int,
        default=None,
        help="holding period (default 5); e.g. 21 monthly — cuts turnover/cost ~4x vs weekly",
    )
    ap.add_argument(
        "--n-jobs",
        type=int,
        default=1,
        help="parallel FactorSpec eval in compute_library (CPU-bound; wall-clock ≈/N)",
    )
    ap.add_argument(
        "extra",
        nargs="*",
        help="optional tokens (e.g. 'fund' for PIT fundamentals)",
    )
    # backward-compat: python script.py hs300+zz500 21 fund
    argv = sys.argv[1:]
    if argv and not argv[0].startswith("-") and "--" not in argv[0]:
        # legacy positional form still works via parse_known_args + manual
        pass
    args = ap.parse_args()
    universe = args.universe
    global HOLD
    if args.hold is not None:
        HOLD = args.hold
    extra = list(args.extra)

    b = cn_ohlcv_panels(universe)
    close = b["close"]
    ret = close.pct_change(fill_method=None)  # pre_close-adjusted; price limits bound daily moves
    print(
        f"CN {universe}: {close.shape[1]} names x {close.shape[0]} days "
        f"({close.index.min().date()}..{close.index.max().date()})"
    )

    member = close.notna()  # PIT membership mask — the honest denominator and selection filter
    lib_feats, skipped = compute_library(
        {**load_alpha101(), **load_alpha191()}, b, n_jobs=args.n_jobs
    )
    sys_feats = systematic.systematic_features(b, (10, 20, 60))
    raw = {**lib_feats, **sys_feats}
    if "fund" in extra:
        # PIT fundamentals (pubDate-aligned, no lookahead) — the slow-information augmentation
        from quant.data.cn_ashare import cn_panel as _cnp

        _p = _cnp(universe)
        for _f in ("roe", "inc_net_profit_year_on_year"):
            try:
                v = _p.fundamental(_f)
                v.index = pd.DatetimeIndex(v.index).tz_localize(None)
                raw[f"fund_{_f}"] = v.reindex(index=close.index, columns=close.columns)
            except Exception as e:
                print(f"  fund {_f} unavailable: {e}")
        try:
            v = _p.valuation("turnover_ratio")
            v.index = pd.DatetimeIndex(v.index).tz_localize(None)
            raw["val_turnover"] = v.reindex(index=close.index, columns=close.columns)
        except Exception as e:
            print(f"  val turnover unavailable: {e}")
    feats, dropped = _clean_features(raw, member)
    print(
        f"features: {len(raw)} computed ({len(lib_feats)} library + {len(sys_feats)} systematic); "
        f"{len(skipped)} specs skipped; {len(dropped)} dropped by coverage<40% -> {len(feats)} used"
        f" [n_jobs={args.n_jobs}]"
    )

    # horizon-matched target: 5-day forward return, observable only at t+5.
    # embargo=HOLD-1 purges the last 4 pre-fit rows whose targets are NOT yet realised at the
    # fit date (without it their post-fit prices leak into the beta — the purge problem).
    fwd = close.pct_change(HOLD, fill_method=None).shift(-HOLD)
    betas = rolling_ridge_betas(feats, fwd, train=252 * 3, refit=21, alpha=10.0, embargo=HOLD - 1)
    score = None
    for k in feats:
        contrib = feats[k].reindex(index=betas.index).mul(betas[k], axis=0)
        score = contrib if score is None else score.add(contrib, fill_value=0.0)
    assert score is not None
    score = score.where(betas.notna().any(axis=1), other=np.nan)
    # rank ONLY true members: the 0-filled non-member cells must not enter the long/short legs
    score = score.where(member)
    start = score.dropna(how="all").index.min()

    for h_ic, lbl in [(1, "1d"), (HOLD, f"{HOLD}d"), (21, "21d")]:
        f_h = close.pct_change(h_ic, fill_method=None).shift(-h_ic)
        ic = rank_ic(score, f_h)
        print(
            f"  rank-IC @ {lbl:>3} horizon: {ic.mean():.4f} (IR {ic.mean() / (ic.std() + 1e-12):.2f})"
        )

    print(f"\n  books (weekly rebalance h={HOLD}, fee {FEE_BPS:.0f}bps):")
    ms = MarketStructure.from_market("cn.stock")

    # academic long-short (short leg untradeable in CN — kept for signal diagnosis only)
    w_ls = _hold_weights(_ls_weights(score), HOLD)
    pnl_ls = (
        (w_ls.shift(1) * ret).sum(axis=1) - w_ls.diff().abs().sum(axis=1) * FEE_BPS / 1e4
    ).dropna()
    _book(pnl_ls[pnl_ls.index >= start], "LS academic (diagnosis)")

    # tradeable: long-only top quintile, MarketStructure-enforced (no-short/price-limit/T+1)
    w_lo = ms.enforce(_hold_weights(_long_weights(score), HOLD), close)
    pnl_lo = (
        (w_lo.shift(1) * ret).sum(axis=1) - w_lo.diff().abs().sum(axis=1) * FEE_BPS / 1e4
    ).dropna()
    pnl_lo = pnl_lo[pnl_lo.index >= start]
    _book(pnl_lo, "LONG-ONLY enforced (absolute)")

    # the honest benchmark for a long-only book: excess over the equal-weight universe
    bench = ret.mean(axis=1).reindex(pnl_lo.index).fillna(0.0)
    _book(pnl_lo - bench, "LONG-ONLY excess vs EW univ")

    # cost sensitivity: CN real all-in cost is above 10bps (stamp 10bps sell-side + slippage)
    pnl20 = None
    for fee in (20.0, 30.0):
        pnl_f = (
            (w_lo.shift(1) * ret).sum(axis=1) - w_lo.diff().abs().sum(axis=1) * fee / 1e4
        ).dropna()
        pnl_f = pnl_f[pnl_f.index >= start]
        ex = pnl_f - bench.reindex(pnl_f.index).fillna(0.0)
        _book(ex, f"LO excess @ {fee:.0f}bps")
        if fee == 20.0:
            pnl20 = ex

    # sub-period decay (the credibility question: is the edge all pre-2017 retail era?)
    assert pnl20 is not None
    print("\n  sub-period decay (LO excess @ 20bps — the realistic book):")
    for lo, hi, lbl in [(None, "2016-12-31", "pre-2017"), ("2017-01-01", None, "2017+")]:
        seg = pnl20.loc[lo:hi]
        if len(seg) > 252:
            m = compute_metrics((1 + seg).cumprod(), periods_per_year=252)
            print(
                f"    [{lbl:<9}] Sharpe {m.sharpe:+.2f} | CAGR {100 * m.summary().get('cagr', 0):+.1f}% | {len(seg)}d"
            )
    yr = (1 + pnl20).groupby(pnl20.index.year).prod() - 1
    print("    yearly:", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))

    # persist artifacts so CPCV / LightGBM / pod-book runs don't recompute 1.5h
    out = Path("research/data_cache")
    out.mkdir(exist_ok=True)
    score.to_parquet(out / f"cn_zoo_score_{universe.replace(chr(43), chr(95))}.parquet")
    pd.DataFrame({"lo_excess_20bps": pnl20, "lo_abs_10bps": pnl_lo, "bench_ew": bench}).to_parquet(
        out / f"cn_zoo_books_{universe.replace(chr(43), chr(95))}.parquet"
    )
    print(f"\n  artifacts saved -> {out}/cn_zoo_score.parquet, cn_zoo_books.parquet")

    imp = betas.abs().mean().sort_values(ascending=False)
    print("\n  top-15 features by mean|beta| (interpretability):")
    for name, val in imp.head(15).items():
        print(f"    {name:<22} {val:.4f}")


if __name__ == "__main__":
    main()
