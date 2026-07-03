"""Idiosyncratic Volatility (IVOL) low-vol cross-sectional anomaly on US mega-caps.

Ang-Hodrick-Xing-Zhang (JF 2006): stocks with LOW residual (after removing market
beta) volatility earn positive risk-adjusted returns. Distinct from BAB (which
sorts on beta) and total-vol low-vol (which is dominated by low beta). The
committed 89-name US universe (2004-2026 daily OHLC) is the fastest sanity test
we have for whether the anomaly survives on a very-mega-cap survivor-biased
subset — a HONEST expected outcome is REJECT (low dispersion at that cap tier);
recording it settles a P2 line in BACKLOG rather than leaving it as an open guess.

  1. gated verdict — long-only low-IVOL basket via run_experiment (data quality +
     truncation + deflated Sharpe + crowding gates; 5-fold purged OOS; realistic
     US 5bps cost).
  2. per-fold Sharpe — headline single number can hide a bad fold; report ALL 5.
  3. 2x cost robustness — a real edge survives cost doubling.
  4. parameter stability — Sharpe under ± lookback / frac.
  5. regime split — 2020-21 rally, 2022 rate-hike bear, 2023-25 recovery
     (also 2008 GFC as a bonus if data lets us).
  6. correlation with existing book — this only clears criterion (I)/2 if the
     stream itself has net-of-cost Sharpe ≥ 0.5 AND is decorrelated from what's
     already in main; mechanical dollar-neutral low correlation does NOT count.
  7. long-short cross-check — the multistrat5 book already found long-short IVOL
     at Sharpe -0.14 on a monthly wide universe; re-test daily / narrow to see
     if the sign flips on the committed panel.

    uv run python research/ivol_lowvol_e2e.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import idiosyncratic_vol, low_ivol_long, monthly_long
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import DEFAULT_REGIMES, regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

STORE = CsvBarStore(root="market_data")
LEDGER = Path("research/ledger")
FEE_BPS = 5.0
LOOKBACK = 60  # trading days — Ang-Hodrick-Xing-Zhang used monthly with ~1-3m windows
FRAC = 0.2  # top / bottom quintile
N_TRIALS = 6  # 1 headline (long-only) + 1 cross-check (long-short) + 4 sensitivity variants
# 2008 GFC needs a wider window than DEFAULT_REGIMES exposes here — surface it explicitly
# so the "crisis alpha" test is visible in the same table.
_REGIMES: dict[str, tuple[str, str]] = {
    **DEFAULT_REGIMES,
    "rally_2020_21": ("2020-05-01", "2021-12-31"),
    "recovery_2023_25": ("2023-01-01", "2025-12-31"),
}


def _close_panel() -> pd.DataFrame:
    """Committed daily closes for all US names under market_data/us/stock/*/1d."""
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    cols: dict[str, pd.Series] = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def _long_short_ivol(
    bundle: dict[str, pd.DataFrame], *, lookback: int, frac: float
) -> pd.DataFrame:
    """Long lowest-IVOL quintile / short highest-IVOL quintile, monthly rebalance.

    Cross-check for the multistrat5 book's monthly-wide finding (Sharpe -0.14),
    on our daily committed panel.
    """
    ivol = idiosyncratic_vol(bundle["close"], lookback=lookback)
    lo = monthly_long(ivol, frac=frac, ascending=True)  # long low-IVOL
    hi = monthly_long(ivol, frac=frac, ascending=False)  # long high-IVOL leg
    return lo - hi  # dollar-neutral: low minus high


def _per_fold_sharpe(
    close: pd.DataFrame,
    signal_fn,
    embargo: int,
    fee_frac: float,
    n_folds: int = 5,
) -> list[tuple[str, str, float]]:
    """Sharpe of each purged/embargoed OOS fold, standalone. The gated Sharpe
    concatenates folds — a bad fold hides in the mean. Reporting them separately
    is a HARD acceptance criterion in the routine's tight-standards spec."""
    rets = close.pct_change(fill_method=None)
    out: list[tuple[str, str, float]] = []
    for train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        del train  # unused — expanding-window, no re-fit needed here
        w = (
            signal_fn({"close": close.loc[: test.max()]})
            .shift(1)
            .reindex(close.loc[: test.max()].index)
            .fillna(0.0)
            .loc[test]
        )
        cost = w.diff().abs().fillna(0.0).sum(axis=1) * fee_frac
        port = (w * rets.loc[test]).sum(axis=1) - cost
        m = compute_metrics((1 + port).cumprod())
        out.append((test.min().date().isoformat(), test.max().date().isoformat(), m.sharpe))
    return out


def _long_only_signal_fn(lookback: int, frac: float):
    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return low_ivol_long(bundle["close"], lookback=lookback, frac=frac)

    return sig


def _long_short_signal_fn(lookback: int, frac: float):
    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _long_short_ivol(bundle, lookback=lookback, frac=frac)

    return sig


def main() -> None:
    close = _close_panel()
    print(
        f"Universe: {close.shape[1]} US names, {close.shape[0]} rows "
        f"({close.index.min().date()} → {close.index.max().date()})\n"
    )

    bundle = {"close": close}
    fee_frac = FEE_BPS / 10_000.0
    embargo = max(LOOKBACK, 21)  # monthly holding (~21 bars)

    # (1) HEADLINE: long-only low-IVOL via gated harness ------------------------
    print("=" * 78)
    print("[1] HEADLINE — long-only low-IVOL basket (canonical parameters)")
    print(f"    lookback={LOOKBACK}, frac={FRAC}, fee=5bps, 5-fold purged OOS")
    print("=" * 78)
    res_lo = run_experiment(
        _long_only_signal_fn(LOOKBACK, FRAC),
        bundle,
        family="ivol_lowvol",
        lookback=LOOKBACK,
        holding=21,
        n_trials=N_TRIALS,
        ledger_root=LEDGER,
        exp_id="ivol_lowvol_long_only",
    )
    print(
        f"  verdict {res_lo.verdict}  OOS Sharpe {res_lo.sharpe:+.2f}  "
        f"MaxDD {res_lo.detail['max_dd']:.1%}"
    )
    for g in res_lo.gates:
        print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")

    # (2) PER-FOLD Sharpe (headline strategy) -----------------------------------
    print("\n[2] PER-FOLD Sharpe (long-only) — must ALL be ≥ 0 to survive tight standards")
    per_fold = _per_fold_sharpe(close, _long_only_signal_fn(LOOKBACK, FRAC), embargo, fee_frac)
    worst = min(s for _, _, s in per_fold)
    for lo_, hi_, s in per_fold:
        print(f"    {lo_} → {hi_}   Sharpe {s:+.2f}")
    print(f"    WORST fold: {worst:+.2f}   (acceptance requires ≥ 0)")

    # (3) 2x COST ROBUSTNESS ---------------------------------------------------
    print("\n[3] 2x COST ROBUSTNESS — an edge that dies at 10bps was never there")
    res_lo_2x = run_experiment(
        _long_only_signal_fn(LOOKBACK, FRAC),
        bundle,
        family="ivol_lowvol_2xcost",
        lookback=LOOKBACK,
        holding=21,
        n_trials=N_TRIALS,
        ledger_root=LEDGER,
        fee_bps=2.0 * FEE_BPS,
        exp_id="ivol_lowvol_long_only_2xcost",
    )
    print(f"    @2x cost:  Sharpe {res_lo_2x.sharpe:+.2f}   MaxDD {res_lo_2x.detail['max_dd']:.1%}")

    # (4) PARAMETER STABILITY --------------------------------------------------
    print("\n[4] PARAMETER STABILITY — 3 neighbouring configs; canonical vs ±20% deviation")
    stability: list[tuple[str, float]] = []
    for lb, fr in [
        (int(LOOKBACK * 0.8), FRAC),
        (int(LOOKBACK * 1.2), FRAC),
        (LOOKBACK, 0.15),
        (LOOKBACK, 0.25),
    ]:
        r = run_experiment(
            _long_only_signal_fn(lb, fr),
            bundle,
            family="ivol_lowvol_sens",
            lookback=lb,
            holding=21,
            n_trials=N_TRIALS,
            ledger_root=LEDGER,
            exp_id=f"ivol_lowvol_lb{lb}_fr{fr:.2f}",
        )
        stability.append((f"lb={lb},frac={fr:.2f}", r.sharpe))
        print(f"    lb={lb:>3} frac={fr:.2f}   Sharpe {r.sharpe:+.2f}")
    canonical_sharpe = res_lo.sharpe
    max_dev = max(abs(s - canonical_sharpe) for _, s in stability) if canonical_sharpe else 0.0
    rel_dev = max_dev / abs(canonical_sharpe) if abs(canonical_sharpe) > 1e-9 else float("inf")
    print(f"    max deviation vs canonical: {max_dev:+.2f}  (relative {rel_dev:.0%})")
    print("    acceptance requires ≤ 30% relative deviation")

    # (5) REGIME BREAKDOWN -----------------------------------------------------
    print("\n[5] REGIME SPLIT — 2020-21 rally, 2022 rate-hike bear, 2023-25, 2008 GFC")
    breakdown = regime_breakdown(res_lo.detail["oos_returns"], _REGIMES)
    print(breakdown.to_string())

    # (6) CORRELATION WITH THE MULTI-ASSET BOOK STREAM ------------------------
    #     Approximate: the equity-basket long-only stream in main is essentially
    #     buy-and-hold-ish SPY. If IVOL's OOS returns correlate too highly with
    #     SPY daily returns, it's not a diversifier. This is a lightweight proxy
    #     — the multi-asset book's actual per-day PnL isn't kept as a CSV in main.
    print("\n[6] CORRELATION with SPY (proxy for the equity leg of the existing book)")
    try:
        spy = STORE.read_bars(Symbol(market="us", kind="stock", code="SPY"), "1d")
        spy_r = spy.set_index("ts")["close"].pct_change(fill_method=None)
        joint = pd.concat(
            [res_lo.detail["oos_returns"].rename("ivol"), spy_r.rename("spy")], axis=1
        ).dropna()
        rho = joint["ivol"].corr(joint["spy"])
        print(f"    corr(IVOL-lowvol OOS, SPY) = {rho:+.2f}  (n={len(joint)})")
        print("    criterion (I)/2 requires |rho| < 0.4 for diversifier claim")
    except Exception as exc:
        print(f"    skipped ({exc})")

    # (7) LONG-SHORT cross-check ------------------------------------------------
    print("\n[7] LONG-SHORT cross-check — daily-narrow re-test of the multistrat5 -0.14")
    res_ls = run_experiment(
        _long_short_signal_fn(LOOKBACK, FRAC),
        bundle,
        family="ivol_lowvol_ls",
        lookback=LOOKBACK,
        holding=21,
        n_trials=N_TRIALS,
        ledger_root=LEDGER,
        exp_id="ivol_lowvol_long_short",
    )
    print(
        f"    verdict {res_ls.verdict}  OOS Sharpe {res_ls.sharpe:+.2f}  "
        f"MaxDD {res_ls.detail['max_dd']:.1%}"
    )

    # ----------------------------- benchmarks --------------------------------
    print("\n[BENCH] buy-and-hold references for context")
    for tk in ("SPY", "QQQ"):
        try:
            r = (
                STORE.read_bars(Symbol(market="us", kind="stock", code=tk), "1d")
                .set_index("ts")["close"]
                .pct_change(fill_method=None)
                .dropna()
            )
            m = compute_metrics((1 + r).cumprod())
            print(
                f"    {tk} raw: Sharpe {m.sharpe:+.2f}  CAGR {m.cagr:+.1%}  MaxDD {m.max_drawdown:.1%}"
            )
        except Exception:
            pass

    # ----------------------------- VERDICT -----------------------------------
    print("\n" + "=" * 78)
    print("VERDICT SUMMARY (routine tight-standards spec)")
    print("=" * 78)
    print(
        f"  headline long-only OOS Sharpe: {res_lo.sharpe:+.2f}   (need ≥1.0 for (I)/1, ≥0.5 for (I)/2)"
    )
    print(f"  worst per-fold Sharpe        : {worst:+.2f}         (need ≥ 0)")
    print(
        f"  2x cost Sharpe               : {res_lo_2x.sharpe:+.2f}   (need positive and material)"
    )
    print(f"  parameter stability          : {rel_dev:.0%}         (need ≤ 30%)")
    print(
        f"  long-short cross-check       : {res_ls.sharpe:+.2f}   (multistrat5 monthly wide had -0.14)"
    )


if __name__ == "__main__":
    main()
