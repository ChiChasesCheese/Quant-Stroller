"""Idiosyncratic-volatility (Ang-Hodrick-Xing-Zhang 2006) LONG-ONLY on US large-caps.

Ang, Hodrick, Xing, Zhang (2006, JoF) — "The Cross-Section of Volatility and Expected
Returns" — sort stocks by CAPM-residual (idiosyncratic) volatility. Low-idio-vol stocks
have historically outperformed on a risk-adjusted basis. Distinct from:
* **low_vol_long** (total vol) — conflates beta with idio, so a low-beta noisy name and a
  high-beta clean name can rank the same way. Idio strips beta first.
* **BAB** (beta) — sorts on systematic exposure, not residual variance.

Long-only (bottom quintile, equal-weight, monthly) — deployable in no-short markets (A-share)
and side-steps the "L/S alpha lives in the short leg" trap that killed PEAD deployment.

Universe: the 74 individual stocks in the committed baseline (SPY / QQQ / IWM / DIA / sector
ETFs / TLT / GLD excluded — those are the market, not names to rank). Survivorship-biased
by construction (today's large caps), which is a real caveat: absolute headline Sharpe is
optimistic vs a true PIT universe. Report vs EQUAL-WEIGHT of the same 74 names as the
apples-to-apples benchmark that shares the same bias — a positive alpha of low_ivol vs
equal-weight 74 is (approximately) survivorship-invariant.

    uv run python research/ivol_e2e.py

Discipline: NO parameter fitting in-sample. lookback=60, frac=0.2 are pre-registered from
the AHXZ literature. We report a full parameter-stability sweep separately, but the headline
uses the pre-registered values only — a swept-best headline is data-mined.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.cross_section import low_ivol_long, low_vol_long
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 25, tzinfo=UTC)
LEDGER = Path("research/ledger")

# The 89 committed US symbols split into (a) individual stocks — our cross-section
# universe — and (b) index/sector/asset-class ETFs which are BENCHMARKS not names to
# rank. Ranking indices against each other is a sector-rotation strategy, a different
# question — this experiment isolates the stock-level idio-vol anomaly.
_BENCHMARKS = {
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
    "TLT",
    "GLD",
}


def _all_committed_us_symbols() -> list[str]:
    root = Path("market_data") / "us" / "stock"
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def _load_close_panel(symbols: list[str]) -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = load_bars(Symbol.parse(f"us.stock.{s}"), START, END, store=store)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def _monthly_returns(daily: pd.Series) -> pd.Series:
    return (1 + daily.fillna(0.0)).resample("ME").prod() - 1


def _fold_sharpes(
    signal_fn, bundle: dict[str, pd.DataFrame], *, n_folds: int, embargo: int, fee_bps: float
) -> list[float]:
    """The per-fold Sharpe of the OOS portfolio — the "worst fold" datum the acceptance
    criterion requires. Uses the same purged/embargoed splits as run_experiment."""
    close = bundle["close"]
    fee = fee_bps / 1e4
    rets = close.pct_change(fill_method=None)
    out: list[float] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        cost = w_test.diff().abs().sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        if port.std() > 0:
            out.append(float(port.mean() / port.std() * np.sqrt(252)))
        else:
            out.append(0.0)
    return out


def _sharpe(r: pd.Series, ppy: int = 252) -> float:
    r = r.dropna()
    if len(r) == 0 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def _equity(r: pd.Series) -> pd.Series:
    return (1 + r.fillna(0.0)).cumprod()


def _regime_windows() -> dict[str, tuple[str, str]]:
    """Windows the acceptance-criteria call out. 2007-10 covers GFC; 2022 is the rate-hike
    bear that killed vol-managed (#45); 2020-21 is COVID; 2023-25 is the recovery."""
    return {
        "GFC (2007-10)": ("2007-01-01", "2010-12-31"),
        "COVID (2020-21)": ("2020-01-01", "2021-12-31"),
        "Bear (2022)": ("2022-01-01", "2022-12-31"),
        "Recovery (2023-25)": ("2023-01-01", "2025-12-31"),
    }


def main() -> None:
    all_syms = _all_committed_us_symbols()
    stock_syms = [s for s in all_syms if s not in _BENCHMARKS]
    print(f"US universe: {len(stock_syms)} individual stocks (of {len(all_syms)} committed)")
    print(f"Excluded benchmarks: {sorted(_BENCHMARKS & set(all_syms))}\n")

    close = _load_close_panel(stock_syms)
    spy_df = load_bars(Symbol.parse("us.stock.SPY"), START, END, store=CsvBarStore())
    market = spy_df.set_index("ts")["close"]
    common = close.index.intersection(market.index)
    close = close.loc[common]
    market = market.loc[common]
    print(f"Close panel: {close.shape}  {close.index.min().date()} -> {close.index.max().date()}\n")

    bundle = {"close": close}

    # ------------------------------------------------------------------ headline signals
    # Pre-registered lookback=60, frac=0.2 from AHXZ (2006).
    def ivol_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return low_ivol_long(b["close"], market, lookback=60, frac=0.2)

    def lvol_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return low_vol_long(b["close"], lookback=60, frac=0.2)

    signals = {"low_ivol": ivol_signal, "low_vol (baseline)": lvol_signal}
    # n_trials = 2 (ivol + lvol tested at headline params). The parameter-stability sweep
    # below is diagnostic only — its results do not feed the headline DSR (would be
    # multiple-testing cheating).
    n_trials = 2

    print("=" * 92)
    print(
        f"{'signal':<24}{'fee':>5}{'OOS Sharpe':>13}{'worst-fold':>13}{'MaxDD':>9}"
        f"{'CAGR':>8}{'DSR P':>8}{'verdict':>10}"
    )
    print("=" * 92)

    headline: dict[str, dict] = {}
    for name, fn in signals.items():
        for fee in (5.0, 10.0):
            res = run_experiment(
                fn,
                bundle,
                family=f"ivol_{name.replace(' (baseline)', '')}",
                lookback=60,
                holding=21,
                n_trials=n_trials,
                fee_bps=fee,
                periods_per_year=252,
                ledger_root=LEDGER,
                exp_id=f"{name.replace(' ', '_')}_{int(fee)}",
            )
            folds = _fold_sharpes(fn, bundle, n_folds=5, embargo=60, fee_bps=fee)
            worst = min(folds) if folds else float("nan")
            m = res.detail["metrics"]
            dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
            dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr else float("nan")
            print(
                f"{name:<24}{int(fee):>5}{res.sharpe:>13.2f}{worst:>13.2f}"
                f"{100 * res.detail['max_dd']:>8.1f}%{100 * m.get('cagr', 0.0):>7.1f}%"
                f"{dsr_p:>8.2f}{res.verdict:>10}"
            )
            headline[(name, fee)] = {"res": res, "folds": folds, "worst": worst, "dsr_p": dsr_p}

    print("=" * 92)

    # ------------------------------------------------------------------ benchmarks (SPY & EW)
    print("\n--- benchmarks (same window as OOS) ---")
    ivol_oos: pd.Series = headline[("low_ivol", 5.0)]["res"].detail["oos_returns"]
    oos_start, oos_end = ivol_oos.index.min(), ivol_oos.index.max()
    spy_ret = market.pct_change(fill_method=None).loc[oos_start:oos_end]
    ew_ret = (close.pct_change(fill_method=None).loc[oos_start:oos_end]).mean(axis=1)
    print(f"  window: {oos_start.date()} -> {oos_end.date()}  ({len(ivol_oos)} bars)")
    for label, r in [("SPY buy&hold", spy_ret), ("EW 74 stocks", ew_ret)]:
        m = compute_metrics(_equity(r), periods_per_year=252)
        print(
            f"  {label:<22}  Sharpe {m.sharpe:>5.2f}   MaxDD {100 * m.max_drawdown:>6.1f}%"
            f"   CAGR {100 * m.cagr:>5.1f}%"
        )

    # ------------------------------------------------------------------ regime split
    print("\n--- regime table (5bps, monthly returns) ---")
    ivol_m = _monthly_returns(ivol_oos)
    spy_m = _monthly_returns(spy_ret)
    ew_m = _monthly_returns(ew_ret)
    header = (
        f"{'window':<22}{'ivol Sharpe':>13}{'ivol total':>12}{'SPY Sharpe':>12}{'SPY total':>11}"
    )
    print(header)
    print("-" * len(header))
    for label, (lo, hi) in _regime_windows().items():
        lo_ts, hi_ts = pd.Timestamp(lo, tz="UTC"), pd.Timestamp(hi, tz="UTC")
        i = ivol_m.loc[lo_ts:hi_ts]
        s = spy_m.loc[lo_ts:hi_ts]
        if i.empty:
            print(f"{label:<22}{'(no data)':>13}")
            continue
        # monthly Sharpe annualized at 12 months/year
        print(
            f"{label:<22}{_sharpe(i, ppy=12):>13.2f}{100 * ((1 + i).prod() - 1):>11.1f}%"
            f"{_sharpe(s, ppy=12):>12.2f}{100 * ((1 + s).prod() - 1):>10.1f}%"
        )

    # ------------------------------------------------------------------ correlations vs book
    print("\n--- correlations (monthly returns) ---")
    lvol_oos: pd.Series = headline[("low_vol (baseline)", 5.0)]["res"].detail["oos_returns"]
    lvol_m = _monthly_returns(lvol_oos)
    df = pd.concat({"ivol": ivol_m, "lvol": lvol_m, "SPY": spy_m, "EW74": ew_m}, axis=1).dropna()
    print(df.corr().round(2).to_string())

    # ------------------------------------------------------------------ parameter stability
    # DIAGNOSTIC — headline is 60/0.2. If the peak is 60/0.2 AND neighbours don't deviate
    # more than 30% from it, the strategy is stable; if the peak is at a corner, warn.
    print("\n--- parameter stability sweep (5bps, OOS Sharpe) — diagnostic only ---")
    print(f"{'lookback / frac':>15}   0.10    0.20    0.30")
    for lb in (30, 60, 120):
        row = [f"{lb:>15}"]
        for fr in (0.10, 0.20, 0.30):

            def fn(b: dict[str, pd.DataFrame], _lb: int = lb, _fr: float = fr) -> pd.DataFrame:
                return low_ivol_long(b["close"], market, lookback=_lb, frac=_fr)

            res = run_experiment(
                fn,
                bundle,
                family="ivol_stability",
                lookback=lb,
                holding=21,
                n_trials=9,  # 3x3 grid honestly counted
                fee_bps=5.0,
                periods_per_year=252,
                ledger_root=LEDGER,
                exp_id=f"stab_lb{lb}_fr{int(fr * 100)}",
            )
            row.append(f"{res.sharpe:>6.2f}")
        print("   ".join(row))

    # ------------------------------------------------------------------ 2x cost survival
    print("\n--- 2x cost survival: edge must persist at 10bps ---")
    for name in ("low_ivol", "low_vol (baseline)"):
        s5 = headline[(name, 5.0)]["res"].sharpe
        s10 = headline[(name, 10.0)]["res"].sharpe
        surv = "PASS" if s10 > 0 else "FAIL"
        print(f"  {name:<24} 5bps {s5:>5.2f} -> 10bps {s10:>5.2f}   [{surv}]")

    # ------------------------------------------------------------------ verdict summary
    ivol_h = headline[("low_ivol", 5.0)]
    print("\n" + "=" * 60)
    print("HEADLINE (basket, low_ivol @ 5bps, lookback=60, frac=0.2)")
    print("=" * 60)
    print(f"  OOS Sharpe    : {ivol_h['res'].sharpe:.2f}")
    print(f"  Worst fold    : {ivol_h['worst']:.2f}")
    print(f"  MaxDD         : {100 * ivol_h['res'].detail['max_dd']:.1f}%")
    print(f"  DSR P         : {ivol_h['dsr_p']:.2f}   (n_trials={n_trials})")
    print(f"  Verdict       : {ivol_h['res'].verdict}")
    print(f"  All folds     : {[round(f, 2) for f in ivol_h['folds']]}")

    # Cross-check: run DSR at n_trials=1 as a pre-registered-single-hypothesis sanity
    ivol_dsr1 = deflated_sharpe_gate(ivol_oos, n_trials=1, periods_per_year=252)
    print(f"  DSR (n_trials=1, single hypothesis): P={ivol_dsr1.detail['prob']:.2f}")


if __name__ == "__main__":
    main()
