"""End-to-end validation of the overnight-return anomaly on US broad-market ETFs.

The routine that spawned this task requires: (i) at least two traditional-market
symbols in the headline; (ii) 5+ years; (iii) 70/30 + 5-fold OOS with per-fold
Sharpe reported (never just the mean); (iv) 2x-cost robustness; (v) parameter
stability; (vi) regime decomposition (2020-21, 2022, 2023-25); (vii) correlation
with existing books; (viii) honest multiple-testing haircut.

This script does all of those on a basket of SPY / QQQ / IWM / DIA -- the four
most liquid US broad-market ETFs, 22.5 years of committed OHLC each (2004-01
to 2026-06). We test three strategies, each on the equal-weight basket:

    A. HOLD-OVERNIGHT-ALWAYS
       Buy at every close, sell at every open. Books
       ``sum_t state * (overnight_ret_t - 2*fee_bps)`` where state=1 always.
       This is the pure Kelly-Clark (2011) directional bet on the anomaly.

    B. OVERNIGHT-MOMENTUM (persistence-conditioned hold-overnight)
       Same as A, but state_t = 1 iff the 20-day sum of overnight returns
       (through t-1) is positive -- Lou-Polk-Skouras (2015) persistence.
       Cuts capital exposure by ~40% and trades signal frequency for hit
       rate.

    C. INTRADAY-ALWAYS (control)
       Buy at every open, sell at every close (flat overnight). Verifies
       Part 1's decomposition: the intraday session should be flat-to-neg
       gross of cost. Not a proposed strategy, only a mechanical mirror.

Each strategy is compared to BUY-AND-HOLD (close-to-close, one purchase, no
subsequent trading cost) at cost = 0 bps and cost = 5 bps and cost = 10 bps
per side. The last is the routine's "2x cost" robustness check.

The routine also asks for a proper OOS gate. Part 4 runs Strategy B through
``run_experiment`` (VectorEngine, 5-fold purged/embargo CV, DSR) using a
synthetic close panel whose pct_change equals the net-of-cost overnight
return, so the harness's Sharpe / DSR verdict is the honest one.

Run:
    uv run python research/overnight_anomaly_e2e.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# qs-q3dn: was root="market_data" — the committed baseline retired 2026-07-11, which left this
# script dead with FileNotFoundError on every host. The cache holds the same CsvBarStore layout.
STORE = CsvBarStore(root=resolve_baseline_root())
UNIVERSE = ("SPY", "QQQ", "IWM", "DIA")  # 4 traditional US broad-market ETFs
LEDGER = LedgerRoot.canonical()
NOTE_JSON = Path("research/overnight_anomaly_results.json")


def load_ohlc() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (open_panel, close_panel), aligned on shared trading days, sorted UTC."""
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for t in UNIVERSE:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            raise RuntimeError(f"missing bars for {t}")
        opens[t] = df.set_index("ts")["open"].astype(float)
        closes[t] = df.set_index("ts")["close"].astype(float)
    o = pd.DataFrame(opens).sort_index().dropna(how="any")
    c = pd.DataFrame(closes).sort_index().dropna(how="any")
    common = o.index.intersection(c.index)
    return o.loc[common], c.loc[common]


def daily_returns(o: pd.DataFrame, c: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Overnight (close_{t-1} -> open_t), intraday (open_t -> close_t),
    close-to-close (close_{t-1} -> close_t)."""
    overnight = (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    intraday = (c / o - 1.0).replace([np.inf, -np.inf], np.nan)
    total = c.pct_change(fill_method=None)
    return {"overnight": overnight, "intraday": intraday, "total": total}


def basket_equal_weight(r: pd.DataFrame) -> pd.Series:
    """Equal-weight the return panel across symbols, per-day rebalance implied."""
    return r.mean(axis=1)


def _sharpe(rets: pd.Series, ppy: int = 252) -> float:
    r = rets.dropna()
    if r.std() == 0 or len(r) < 2:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def _annualised_return(rets: pd.Series, ppy: int = 252) -> float:
    r = rets.dropna()
    if r.empty:
        return 0.0
    return float((1.0 + r.mean()) ** ppy - 1.0)


def _maxdd(rets: pd.Series) -> float:
    eq = (1.0 + rets.fillna(0.0)).cumprod()
    if eq.empty:
        return 0.0
    return float((eq / eq.cummax() - 1.0).min())


def strategy_returns(
    ret_panel: pd.DataFrame,
    state: pd.DataFrame | pd.Series,
    fee_per_side_bps: float,
    *,
    per_day_sides: int,
) -> pd.Series:
    """Basket return of a state-gated session-return strategy.

    ``ret_panel`` is one of the ``daily_returns`` frames (a shape
    (T, N_ETFS) return panel). ``state`` is a boolean gate at the same shape
    (or scalar broadcast). ``fee_per_side_bps`` * ``per_day_sides`` gives the
    daily transaction cost incurred WHILE the state is 1 (2 sides for the
    overnight or intraday leg; 0 for buy-and-hold after initial fill).

    The realised per-day per-symbol return is:

        r_t = state_{t-1} * ret_panel_t - state_{t-1} * (fee_bps/10000 * sides)

    the -1 shift enforces causality (state chosen at t-1 realises at t).
    """
    if isinstance(state, pd.Series):
        state_df = pd.concat({c: state for c in ret_panel.columns}, axis=1)
    else:
        state_df = state.reindex_like(ret_panel).fillna(0.0)
    prev = state_df.shift(1).fillna(0.0).astype(float)
    fee_frac = fee_per_side_bps * per_day_sides / 10_000.0
    per_sym = prev * ret_panel.fillna(0.0) - prev * fee_frac
    return per_sym.mean(axis=1)


def buy_and_hold_returns(ret_panel: pd.DataFrame, fee_per_side_bps: float) -> pd.Series:
    """Buy-and-hold: one purchase at t=0, no subsequent trades.

    Under the standard weights-x-returns basket accounting, the entry cost
    is a single ``fee_bps`` at t=0 (spread across all symbols); we treat
    that as a tiny one-time drag on the first-day return.
    """
    r = ret_panel.mean(axis=1).copy()
    if not r.empty:
        r.iloc[0] = r.iloc[0] - fee_per_side_bps / 10_000.0
    return r


def n_fold_expanding(rets: pd.Series, n_folds: int = 5, ppy: int = 252) -> list[dict[str, float]]:
    """Expanding-window 5-fold OOS: at each fold f in [1..n_folds], the OOS
    slice is the f-th equal-length chunk of the return series; the training
    slice is everything before it (we don't refit anything here, so the
    training set is only used to align the anomaly-decomposition report --
    a strategy that has no parameters to fit trivially satisfies this)."""
    r = rets.dropna()
    if len(r) < n_folds:
        return []
    fold_size = len(r) // n_folds
    out: list[dict[str, float]] = []
    for f in range(n_folds):
        start = f * fold_size
        end = (f + 1) * fold_size if f < n_folds - 1 else len(r)
        fold_r = r.iloc[start:end]
        out.append(
            {
                "fold": f + 1,
                "start": str(fold_r.index[0].date()),
                "end": str(fold_r.index[-1].date()),
                "sharpe": _sharpe(fold_r, ppy),
                "ann_return": _annualised_return(fold_r, ppy),
                "max_dd": _maxdd(fold_r),
            }
        )
    return out


def train_test_70_30(rets: pd.Series, ppy: int = 252) -> tuple[dict[str, float], dict[str, float]]:
    r = rets.dropna()
    split = int(len(r) * 0.7)
    tr, te = r.iloc[:split], r.iloc[split:]
    return (
        {
            "start": str(tr.index[0].date()),
            "end": str(tr.index[-1].date()),
            "sharpe": _sharpe(tr, ppy),
            "ann_return": _annualised_return(tr, ppy),
            "max_dd": _maxdd(tr),
        },
        {
            "start": str(te.index[0].date()),
            "end": str(te.index[-1].date()),
            "sharpe": _sharpe(te, ppy),
            "ann_return": _annualised_return(te, ppy),
            "max_dd": _maxdd(te),
        },
    )


def regime_split(rets: pd.Series, ppy: int = 252) -> dict[str, dict[str, float]]:
    """The routine's mandatory 3 regimes."""
    r = rets.dropna()

    def slice_stats(a: pd.Timestamp, b: pd.Timestamp) -> dict[str, float]:
        sub = r.loc[a:b]
        if sub.empty:
            return {"sharpe": 0.0, "ann_return": 0.0, "max_dd": 0.0, "n_days": 0.0}
        return {
            "sharpe": _sharpe(sub, ppy),
            "ann_return": _annualised_return(sub, ppy),
            "max_dd": _maxdd(sub),
            "n_days": float(len(sub)),
        }

    return {
        "covid_and_rally_2020_2021": slice_stats(
            pd.Timestamp("2020-01-01", tz="UTC"), pd.Timestamp("2021-12-31", tz="UTC")
        ),
        "hike_bear_2022": slice_stats(
            pd.Timestamp("2022-01-01", tz="UTC"), pd.Timestamp("2022-12-31", tz="UTC")
        ),
        "post_2023": slice_stats(
            pd.Timestamp("2023-01-01", tz="UTC"), pd.Timestamp("2026-06-30", tz="UTC")
        ),
        "gfc_2008": slice_stats(
            pd.Timestamp("2008-01-01", tz="UTC"), pd.Timestamp("2009-12-31", tz="UTC")
        ),
    }


def parameter_stability(
    o: pd.DataFrame, c: pd.DataFrame, windows: tuple[int, ...], fee: float
) -> list[dict[str, float]]:
    """Report basket OOS Sharpe over 3+ neighbouring window sizes so the
    reader can see how brittle the choice of window is."""
    overnight = (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    out = []
    for w in windows:
        mom = overnight.rolling(w, min_periods=w).sum()
        state = (mom > 0.0).astype(float)
        rets = strategy_returns(overnight, state, fee, per_day_sides=2)
        out.append(
            {
                "window": w,
                "sharpe": _sharpe(rets),
                "ann_return": _annualised_return(rets),
                "max_dd": _maxdd(rets),
                "avg_exposure": float(state.mean().mean()),
            }
        )
    return out


def correlation_vs_spy_buy_hold(strategy_rets: pd.Series, close_spy: pd.Series) -> float:
    spy = close_spy.pct_change().dropna()
    both = pd.concat([strategy_rets.rename("s"), spy.rename("spy")], axis=1).dropna()
    if len(both) < 30:
        return float("nan")
    return float(both["s"].corr(both["spy"]))


def make_signal_fn(window: int) -> object:
    """A signal function that reads ``bundle['close']`` (synthetic net-overnight
    price) and ``bundle['overnight']`` (the raw overnight return panel) and
    emits a state = 1 whenever trailing overnight momentum is positive."""

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        overnight = bundle["overnight"]
        close = bundle["close"]
        mom = overnight.rolling(window, min_periods=window).sum()
        w = (mom > 0.0).astype(float)
        return w.reindex(index=close.index, columns=close.columns).fillna(0.0)

    return signal_fn


def run_harness_gate(
    overnight_panel: pd.DataFrame,
    fee_per_side_bps: float,
    *,
    window: int,
    n_trials: int,
) -> dict[str, float | str]:
    """Feed the strategy through ``run_experiment`` so the DSR / truncation gates
    give a verdict on the same signal.

    We build a synthetic net-of-cost overnight-close panel: each day's
    "close-to-close" return equals ``overnight_ret - 2*fee_per_side`` if held,
    zero if flat. Signal weights of 0/1 * pct_change(synthetic_close) reproduces
    the strategy's real net-of-cost P&L, and the harness applies its own extra
    turnover-cost using fee_bps=0 (we've baked the cost into the price series).
    """
    fee_frac = 2.0 * fee_per_side_bps / 10_000.0
    net_overnight = overnight_panel.fillna(0.0) - fee_frac
    synth_close = (1.0 + net_overnight).cumprod()
    bundle: dict[str, pd.DataFrame] = {
        "close": synth_close,
        "overnight": overnight_panel.fillna(0.0),
    }
    res = run_experiment(
        make_signal_fn(window),
        bundle,
        family="overnight_anom_ts_etf",
        stack="alpha",
        # qs-pg3r: a ZERO-cost run is a diagnostic upper bound, not a strategy anyone can trade,
        # so it is a control arm. It mattered: the c0 row (Sharpe 1.167) was the whole family's
        # PASS headline on the scoreboard — outranking the cost-bearing arms that are REJECT and
        # contradicting the true-cost adjudication already made in PR #522 / qs-z2m8. The
        # realizable cost levels (5/10 bps here, 0.6/2.8 in the truecost script) stay strategy
        # arms; only the impossible one is demoted.
        arm="control" if fee_per_side_bps == 0.0 else "strategy",
        lookback=window,
        holding=1,
        n_trials=n_trials,
        ledger_root=LEDGER,
        periods_per_year=252,
        fee_bps=0.0,  # baked in
        exp_id=f"overnight_anom_ts_etf_w{window}_c{fee_per_side_bps:g}",
    )
    return {
        "verdict": res.verdict,
        "sharpe": res.sharpe,
        "max_dd": float(res.detail.get("max_dd", float("nan"))),
        "dsr_prob": float(
            next(
                (
                    g.detail.get("prob", float("nan"))
                    for g in res.gates
                    if g.name == "deflated_sharpe"
                ),
                float("nan"),
            )
        ),
        "gates_failed": ",".join(g.name for g in res.gates if g.severity.value == "fail"),
    }


def main() -> None:
    print(f"[universe] {UNIVERSE}")
    o, c = load_ohlc()
    print(
        f"[data] {c.shape[0]} bars, {c.shape[1]} names, {c.index[0].date()} -> {c.index[-1].date()}"
    )

    rets = daily_returns(o, c)
    overnight, intraday, total = rets["overnight"], rets["intraday"], rets["total"]

    # --- Part 1: decomposition (proof the anomaly is present) ------------
    print("\n[Part 1] where does the equity premium come from? (basket, gross)")
    part1: dict[str, dict[str, float]] = {}
    for lab, r in [
        ("overnight (close->open)", basket_equal_weight(overnight)),
        ("intraday  (open->close)", basket_equal_weight(intraday)),
        ("close-to-close", basket_equal_weight(total)),
    ]:
        m = compute_metrics((1.0 + r.fillna(0.0)).cumprod())
        part1[lab] = {
            "sharpe": m.sharpe,
            "cagr": m.cagr,
            "max_dd": m.max_drawdown,
        }
        print(
            f"  {lab:26s}  Sharpe {m.sharpe:+.2f}  CAGR {m.cagr:+.1%}  MaxDD {m.max_drawdown:.1%}"
        )

    # --- Part 2: net-of-cost strategy comparison at 3 cost levels ---------
    print("\n[Part 2] strategy net-of-cost basket returns (equal-weight SPY/QQQ/IWM/DIA):")
    print(
        f"  {'strategy':32s} {'fee_bps/side':>13s} {'Sharpe':>7s} {'CAGR':>7s} {'MaxDD':>7s} {'corr(SPY)':>10s}"
    )
    part2: list[dict[str, float | str]] = []
    spy_close = c["SPY"]
    for fee_bps in (0.0, 5.0, 10.0):
        # A. HOLD-OVERNIGHT-ALWAYS (state = 1)
        state_ones = pd.DataFrame(1.0, index=overnight.index, columns=overnight.columns)
        r_a = strategy_returns(overnight, state_ones, fee_bps, per_day_sides=2)
        # B. OVERNIGHT-MOMENTUM (20d persistence gate)
        mom = overnight.rolling(20, min_periods=20).sum()
        state_gated = (mom > 0.0).astype(float)
        r_b = strategy_returns(overnight, state_gated, fee_bps, per_day_sides=2)
        # C. INTRADAY-ALWAYS (state = 1, but on intraday returns; still 2 sides/day)
        r_c = strategy_returns(intraday, state_ones, fee_bps, per_day_sides=2)
        # D. BUY-AND-HOLD (single entry cost only)
        r_d = buy_and_hold_returns(total, fee_bps)
        for lab, r in [
            ("A. overnight-always", r_a),
            ("B. overnight-mom(w=20)", r_b),
            ("C. intraday-always (control)", r_c),
            ("D. buy-and-hold basket", r_d),
        ]:
            rec = {
                "strategy": lab,
                "fee_bps": fee_bps,
                "sharpe": _sharpe(r),
                "cagr": float(
                    (1.0 + r.fillna(0.0)).cumprod().iloc[-1] ** (252 / max(len(r), 1)) - 1.0
                ),
                "max_dd": _maxdd(r),
                "corr_spy_buy_hold": correlation_vs_spy_buy_hold(r, spy_close),
            }
            part2.append(rec)
            print(
                f"  {lab:32s} {fee_bps:13.1f} {rec['sharpe']:+7.2f} "
                f"{rec['cagr']:+7.1%} {rec['max_dd']:7.1%} {rec['corr_spy_buy_hold']:+10.2f}"
            )

    # --- Part 3: 5-fold expanding OOS on strategy B, at each cost level ---
    print("\n[Part 3] 5-fold expanding OOS Sharpe on strategy B (overnight-mom 20d):")
    print(
        f"  {'fee_bps/side':>13s} {'f1':>7s} {'f2':>7s} {'f3':>7s} {'f4':>7s} {'f5':>7s} {'worst':>7s} {'mean':>7s}"
    )
    part3: dict[str, list[dict[str, float]]] = {}
    for fee_bps in (0.0, 5.0, 10.0):
        mom = overnight.rolling(20, min_periods=20).sum()
        state_gated = (mom > 0.0).astype(float)
        r_b = strategy_returns(overnight, state_gated, fee_bps, per_day_sides=2)
        folds = n_fold_expanding(r_b, n_folds=5)
        part3[f"fee_{fee_bps:g}"] = folds
        sharpes = [f["sharpe"] for f in folds]
        worst = min(sharpes) if sharpes else float("nan")
        avg = sum(sharpes) / len(sharpes) if sharpes else float("nan")
        print(
            f"  {fee_bps:13.1f}"
            + "".join(f"{s:+7.2f}" for s in sharpes)
            + f"{worst:+7.2f}{avg:+7.2f}"
        )

    # --- Part 4: 70/30 train/test on strategy B ---------------------------
    print("\n[Part 4] 70/30 train / test split on strategy B (20d, 5bps/side):")
    mom = overnight.rolling(20, min_periods=20).sum()
    state_gated = (mom > 0.0).astype(float)
    r_b_5bps = strategy_returns(overnight, state_gated, 5.0, per_day_sides=2)
    tr, te = train_test_70_30(r_b_5bps)
    print(
        f"  train ({tr['start']} -> {tr['end']}): Sharpe {tr['sharpe']:+.2f}  CAGR {tr['ann_return']:+.1%}  MaxDD {tr['max_dd']:.1%}"
    )
    print(
        f"  test  ({te['start']} -> {te['end']}): Sharpe {te['sharpe']:+.2f}  CAGR {te['ann_return']:+.1%}  MaxDD {te['max_dd']:.1%}"
    )

    # --- Part 5: regime split for strategy B at 5bps ----------------------
    print("\n[Part 5] regime breakdown for strategy B at 5bps/side:")
    reg = regime_split(r_b_5bps)
    for k, v in reg.items():
        print(
            f"  {k:32s}  Sharpe {v['sharpe']:+.2f}  CAGR {v['ann_return']:+.1%}  MaxDD {v['max_dd']:.1%}  n_days {int(v['n_days'])}"
        )

    # --- Part 6: parameter stability across window sizes ------------------
    print("\n[Part 6] parameter stability at 5bps (window sweep):")
    stab = parameter_stability(o, c, (10, 20, 40, 60), 5.0)
    for row in stab:
        print(
            f"  window={row['window']:>3}  Sharpe {row['sharpe']:+.2f}  CAGR {row['ann_return']:+.1%}  "
            f"MaxDD {row['max_dd']:.1%}  avg exposure {row['avg_exposure']:.1%}"
        )

    # --- Part 7: run_experiment DSR verdict -------------------------------
    # n_trials: 4 windows x 3 cost levels = 12 explicit tries this session.
    print("\n[Part 7] run_experiment DSR gate on strategy B (n_trials=12 for the sweep):")
    part7: list[dict[str, float | str]] = []
    for fee_bps in (0.0, 5.0, 10.0):
        for window in (10, 20, 40, 60):
            row = run_harness_gate(overnight, fee_bps, window=window, n_trials=12)
            row_full = {"fee_bps": fee_bps, "window": window, **row}
            part7.append(row_full)
            print(
                f"  window={window:>3} fee={fee_bps:4.1f}  verdict={row['verdict']:<6s} "
                f"Sharpe {row['sharpe']:+.2f}  MaxDD {row['max_dd']:.1%}  DSR_prob {row['dsr_prob']:.3f}  "
                f"failed={row['gates_failed']}"
            )

    NOTE_JSON.write_text(
        json.dumps(
            {
                "universe": list(UNIVERSE),
                "coverage": {
                    "start": str(c.index[0].date()),
                    "end": str(c.index[-1].date()),
                    "n_bars": len(c),
                },
                "part1_decomposition": part1,
                "part2_strategy_matrix": part2,
                "part3_5fold_oos": part3,
                "part4_train_test": {"train": tr, "test": te},
                "part5_regime": reg,
                "part6_parameter_stability": stab,
                "part7_harness_gate": part7,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\n[persisted] {NOTE_JSON}")


if __name__ == "__main__":
    main()
