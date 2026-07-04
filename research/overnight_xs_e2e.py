"""Overnight vs intraday decomposition — cross-sectional pick on US equity ETFs (basket).

The thesis (Lou-Polk-Skouras 2019): on US equities the overnight leg (open_t / close_{t-1} - 1)
carries most of the long-run drift; the intraday leg (close_t / open_t - 1) is closer to zero.
A cross-sectional ranker that reads *only* the overnight leg should tilt toward ETFs where the
institutional/overnight bid has been strongest — a different signal than close-to-close momentum
(cs_momentum), which mixes both legs.

Universe (basket, no single-symbol cherry-pick):
  Broad ETFs — SPY, QQQ, IWM, DIA
  Sector ETFs — XLE, XLF, XLK, XLI, XLB, XLP, XLU, XLV, XLY
  (= 13 US equity ETFs, OHLC available in ``market_data/us/stock/`` from 2004-01-02.)

Two ranking scores are compared (multiple-testing accounted):
  overnight_score(L)                  — rolling L-day cumulative overnight return
  overnight_minus_intraday_score(L)   — rolling L-day cumulative (overnight - intraday)

Strategy: monthly rebalance to top-K equal-weight; long-only (US market is shortable but we're
looking for a true diversifier, not a leveraged short book). Baseline benchmark = equal-weight
buy-and-hold of the same 13 ETFs and cs_momentum on the same universe.

Cost: 5 bps per trade side (US mandate). Also stress-tested at 10 bps (2x).

Gates: run_experiment does data-quality + truncation-invariance + deflated-Sharpe (n_trials
counts the entire sweep) + crowding.

Regime split: 2004-2007 (pre-GFC), 2008-2009 (GFC), 2010-2019 (secular bull), 2020-2021 (COVID),
2022 (rate hike bear), 2023-2025 (recovery).

    uv run python research/overnight_xs_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.overnight import overnight_returns, overnight_score
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

UNIVERSE = [
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLE",
    "XLF",
    "XLK",
    "XLI",
    "XLB",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
]
START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 1, 1, tzinfo=UTC)
LEDGER = Path("research/ledger")


def _load_panels() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (open, close) wide panels indexed on trading dates over the full sample."""
    store = CsvBarStore()
    frames = {}
    for s in UNIVERSE:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", start=START, end=END)
        frames[s] = df.set_index("ts")[["open", "close"]]
    opn = pd.DataFrame({s: f["open"] for s, f in frames.items()}).sort_index()
    cls = pd.DataFrame({s: f["close"] for s, f in frames.items()}).sort_index()
    return opn, cls


def _month_starts(idx: pd.DatetimeIndex) -> np.ndarray:
    """Boolean mask of the first trading day of each calendar month — strictly causal."""
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.zeros(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def make_signal_fn(
    open_px: pd.DataFrame,
    *,
    lookback: int,
    top_k: int,
    use_spread: bool,
) -> SignalFn:
    """Build a signal function that ranks the universe cross-sectionally and picks top-K.

    ``bundle["close"]`` is the wide close panel (the harness supplies this at every fold from
    truncated views); we index ``open_px`` on the same rows to compute overnight/intraday.

    The rebalance mask is derived on the truncated bundle, so a future truncation cannot change
    weights on shared dates — passes the harness's truncation-invariance gate.
    """

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        opn = open_px.reindex(close.index)
        if use_spread:
            on = overnight_returns(opn, close)
            day = close / opn - 1.0
            legs = (on - day).rolling(lookback, min_periods=lookback).sum()
        else:
            legs = overnight_score(opn, close, lookback=lookback)

        reb = _month_starts(pd.DatetimeIndex(close.index))
        # ``rank(axis=1)`` with method='first' gives deterministic tie-break by column order.
        w = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
        for i in np.flatnonzero(reb):
            row = legs.iloc[i].dropna()
            if len(row) < top_k:
                continue
            picks = row.nlargest(top_k).index
            weights = pd.Series(0.0, index=close.columns)
            weights[picks] = 1.0 / top_k
            w.iloc[i] = weights
        return w.ffill().fillna(0.0)

    return signal


# ---------------------------------------------------------------------------
# helpers for regime + fold + benchmark reporting
# ---------------------------------------------------------------------------


REGIMES: list[tuple[str, str, str]] = [
    ("pre_gfc  2004-2007", "2004-01-01", "2007-12-31"),
    ("gfc      2008-2009", "2008-01-01", "2009-12-31"),
    ("bull     2010-2019", "2010-01-01", "2019-12-31"),
    ("covid    2020-2021", "2020-01-01", "2021-12-31"),
    ("rates    2022      ", "2022-01-01", "2022-12-31"),
    ("recover  2023-2025", "2023-01-01", "2025-12-31"),
]


def _sharpe(rets: pd.Series, ppy: int = 252) -> float:
    r = rets.dropna()
    if len(r) < 30 or r.std() == 0:
        return float("nan")
    return float(r.mean() / r.std() * np.sqrt(ppy))


def regime_table(rets: pd.Series) -> pd.DataFrame:
    rows = []
    for name, lo, hi in REGIMES:
        seg = rets[(rets.index >= lo) & (rets.index <= hi)]
        rows.append(
            {
                "regime": name,
                "n_days": len(seg),
                "sharpe": _sharpe(seg),
                "cum_return": float((1 + seg).prod() - 1) if len(seg) else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def kfold_rets(
    signal_fn,
    bundle: dict[str, pd.DataFrame],
    *,
    n_folds: int,
    embargo: int,
    fee: float,
) -> list[pd.Series]:
    """Per-fold OOS returns using the harness engine — same math as run_experiment but exposes each fold."""
    from quant.backtest.engine import VectorEngine
    from quant.experiment.splits import purged_embargo_split

    close = bundle["close"]
    rets = close.pct_change(fill_method=None)
    fold_rets = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        dw = w_test.diff().abs().fillna(0.0)
        cost = dw.sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        fold_rets.append(port)
    _ = VectorEngine  # keep import used
    return fold_rets


def train_test_70_30(
    signal_fn,
    bundle: dict[str, pd.DataFrame],
    *,
    embargo: int,
    fee: float,
) -> tuple[pd.Series, pd.Series]:
    close = bundle["close"]
    rets = close.pct_change(fill_method=None)
    split = int(0.7 * len(close))
    train_idx = close.index[:split]
    # apply embargo between train and test to prevent leakage across the split boundary
    test_idx = close.index[split + embargo :]
    # signal is computed on the full up-to-test data (causal), then evaluated on train/test slices.
    w = signal_fn(bundle).shift(1).reindex(close.index).fillna(0.0)
    train_ret = (w.loc[train_idx] * rets.loc[train_idx]).sum(axis=1) - w.loc[
        train_idx
    ].diff().abs().fillna(0.0).sum(axis=1) * fee
    test_ret = (w.loc[test_idx] * rets.loc[test_idx]).sum(axis=1) - w.loc[
        test_idx
    ].diff().abs().fillna(0.0).sum(axis=1) * fee
    return train_ret, test_ret


def cs_momentum_baseline_weights(close: pd.DataFrame, *, lookback: int, top_k: int) -> pd.DataFrame:
    """cs_momentum-style baseline: rank on close.pct_change(lookback), monthly hold, top-K."""
    ret = close.pct_change(lookback)
    reb = _month_starts(pd.DatetimeIndex(close.index))
    w = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    for i in np.flatnonzero(reb):
        row = ret.iloc[i].dropna()
        if len(row) < top_k:
            continue
        picks = row.nlargest(top_k).index
        weights = pd.Series(0.0, index=close.columns)
        weights[picks] = 1.0 / top_k
        w.iloc[i] = weights
    return w.ffill().fillna(0.0)


def apply_weights(w: pd.DataFrame, close: pd.DataFrame, *, fee: float) -> pd.Series:
    rets = close.pct_change(fill_method=None)
    ws = w.shift(1).reindex(close.index).fillna(0.0)
    dw = ws.diff().abs().fillna(0.0)
    return (ws * rets).sum(axis=1) - dw.sum(axis=1) * fee


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main() -> None:
    print("=== Overnight/intraday cross-sectional pick on US equity ETFs ===\n")
    opn, cls = _load_panels()
    print(f"Universe ({len(UNIVERSE)} ETFs): {UNIVERSE}")
    print(
        f"Sample: {cls.index.min().date()} -> {cls.index.max().date()}  ({len(cls)} trading days)\n"
    )

    bundle = {"close": cls}

    # ------ MAIN CONFIG (pre-registered) ---------------------------------
    # A single main config to be judged. Parameters chosen from literature:
    #   lookback=63 (~3 months of overnight momentum — the standard mid-horizon signal)
    #   top_k=5 out of 13 (top ~38% — enough breadth for diversification)
    #   holding = monthly rebalance (embedded in signal_fn's month_starts mask)
    # We report BOTH scores because they represent one grid; deflated_sharpe pays for both.
    lookback_, topk_ = 63, 5
    fee_1x_ = 5.0 / 10_000.0
    fee_2x_ = 10.0 / 10_000.0
    n_trials_ = 12  # two scores x six near-neighbor param settings; conservative accounting

    print(f"Main config: lookback={lookback_}, top_k={topk_}, fee=5bps, monthly rebalance")
    print(f"n_trials (multi-testing count for DSR) = {n_trials_} (2 scores x 6 param grid)\n")

    fn_on = make_signal_fn(opn, lookback=lookback_, top_k=topk_, use_spread=False)
    fn_sp = make_signal_fn(opn, lookback=lookback_, top_k=topk_, use_spread=True)

    res_on = run_experiment(
        fn_on,
        bundle,
        family="overnight_xs",
        lookback=lookback_,
        holding=21,
        n_trials=n_trials_,
        ledger_root=LEDGER,
        exp_id="ovn_xs_score",
        market="us.stock",
        fee_bps=5.0,
    )
    res_sp = run_experiment(
        fn_sp,
        bundle,
        family="overnight_xs",
        lookback=lookback_,
        holding=21,
        n_trials=n_trials_,
        ledger_root=LEDGER,
        exp_id="ovn_xs_spread",
        market="us.stock",
        fee_bps=5.0,
    )

    print("---- run_experiment (with gates) at 5bps ----")
    for tag, r in [("overnight-only score", res_on), ("overnight-minus-intraday", res_sp)]:
        gates_line = " ".join(f"{g.name}:{g.severity.value}" for g in r.gates)
        print(
            f"  {tag:26} verdict={r.verdict}  Sharpe={r.sharpe:+.2f}  MaxDD={r.detail['max_dd']:+.1%}"
        )
        print(f"    gates: {gates_line}")

    # --- basket-level: pick the pre-registered headline (overnight-only) ---
    headline_res = res_on
    headline_name = "overnight-only score"
    headline_rets = headline_res.detail["oos_returns"]
    print(f"\nHeadline chosen: {headline_name} (pre-registered)")

    # ------ 5-FOLD PER-FOLD SHARPE + WORST FOLD -------------------------
    print("\n---- 5-fold expanding OOS per-fold Sharpe (headline signal, 5bps) ----")
    fold_rets = kfold_rets(fn_on, bundle, n_folds=5, embargo=63, fee=fee_1x_)
    per_fold_sr = []
    for i, fr in enumerate(fold_rets, 1):
        sr = _sharpe(fr)
        n = len(fr)
        span = f"{fr.index.min().date()} -> {fr.index.max().date()}" if n else "empty"
        per_fold_sr.append(sr)
        print(f"  fold {i}  n={n:5d}  {span}  Sharpe={sr:+.2f}")
    per_fold_sr_arr = np.array(per_fold_sr)
    print(
        f"  fold Sharpe: mean={np.nanmean(per_fold_sr_arr):+.2f}  min={np.nanmin(per_fold_sr_arr):+.2f}  max={np.nanmax(per_fold_sr_arr):+.2f}"
    )

    # ------ 70/30 TRAIN/TEST -------------------------------------------
    print("\n---- 70/30 train/test split (headline signal, 5bps) ----")
    train_ret, test_ret = train_test_70_30(fn_on, bundle, embargo=63, fee=fee_1x_)
    print(
        f"  train Sharpe={_sharpe(train_ret):+.2f}  n={len(train_ret)}  {train_ret.index.min().date()} -> {train_ret.index.max().date()}"
    )
    print(
        f"  test  Sharpe={_sharpe(test_ret):+.2f}  n={len(test_ret)}  {test_ret.index.min().date()} -> {test_ret.index.max().date()}"
    )

    # ------ 2x COST ROBUSTNESS ------------------------------------------
    print("\n---- 2x cost robustness (10bps) ----")
    res_on_2x = run_experiment(
        fn_on,
        bundle,
        family="overnight_xs_2x_cost",
        lookback=lookback_,
        holding=21,
        n_trials=n_trials_,
        ledger_root=LEDGER,
        exp_id="ovn_xs_score_2x",
        market="us.stock",
        fee_bps=10.0,
    )
    print(
        f"  overnight-only @ 10bps: Sharpe={res_on_2x.sharpe:+.2f}  MaxDD={res_on_2x.detail['max_dd']:+.1%}"
    )

    fold_rets_2x = kfold_rets(fn_on, bundle, n_folds=5, embargo=63, fee=fee_2x_)
    print(f"  5-fold Sharpes @ 10bps: {[f'{_sharpe(r):+.2f}' for r in fold_rets_2x]}")

    # ------ PARAMETER SENSITIVITY (>=3 near-neighbor configs) -----------
    print("\n---- parameter sensitivity (near-neighbor, 5bps, run_experiment gated) ----")
    param_grid: list[tuple[int, int]] = [(42, 4), (42, 5), (63, 4), (63, 5), (63, 6), (84, 5)]
    param_out = []
    for lb, k in param_grid:
        fn = make_signal_fn(opn, lookback=lb, top_k=k, use_spread=False)
        r = run_experiment(
            fn,
            bundle,
            family="overnight_xs_sweep",
            lookback=lb,
            holding=21,
            n_trials=n_trials_,
            ledger_root=LEDGER,
            exp_id=f"ovn_lb{lb}_k{k}",
            market="us.stock",
            fee_bps=5.0,
        )
        param_out.append((lb, k, r.sharpe, r.detail["max_dd"], r.verdict))
        print(
            f"  lb={lb:3d} k={k}  Sharpe={r.sharpe:+.2f}  MaxDD={r.detail['max_dd']:+.1%}  {r.verdict}"
        )

    param_srs = [x[2] for x in param_out]
    best_sr = max(param_srs)
    others = [s for lb, k, s, _, _ in param_out if not (lb == lookback_ and k == topk_)]
    print(
        f"  best={best_sr:+.2f}  mean-of-others={np.mean(others):+.2f}  "
        f"max deviation from headline={max(abs(headline_res.sharpe - s) for s in param_srs):+.2f}"
    )

    # ------ REGIME SPLIT ------------------------------------------------
    print("\n---- Regime split (headline signal, 5bps) ----")
    print(regime_table(headline_rets).to_string(index=False))

    # ------ BENCHMARK COMPARISONS + CORRELATIONS ------------------------
    print("\n---- benchmarks and correlations (5bps) ----")

    # Equal-weight basket buy-and-hold (rebalanced monthly to 1/N)
    ew_w = pd.DataFrame(np.nan, index=cls.index, columns=cls.columns)
    reb = _month_starts(pd.DatetimeIndex(cls.index))
    ew_w.iloc[reb] = 1.0 / len(UNIVERSE)
    ew_w = ew_w.ffill().fillna(0.0)
    ew_rets = apply_weights(ew_w, cls, fee=fee_1x_)

    # cs_momentum baseline on same universe: same lookback/top_k for a fair "does overnight add value?"
    csm_w = cs_momentum_baseline_weights(cls, lookback=lookback_, top_k=topk_)
    csm_rets = apply_weights(csm_w, cls, fee=fee_1x_)

    # SPY buy-and-hold (single-symbol reference — do NOT use as headline)
    spy_ret = cls["SPY"].pct_change(fill_method=None)

    print(f"  headline overnight-xs     : full Sharpe={_sharpe(headline_rets):+.2f}")
    print(
        f"  cs_momentum on same univ  : full Sharpe={_sharpe(csm_rets):+.2f}  (same lookback/top_k)"
    )
    print(f"  equal-weight basket B&H   : full Sharpe={_sharpe(ew_rets):+.2f}")
    print(f"  SPY buy-and-hold          : full Sharpe={_sharpe(spy_ret):+.2f}  (reference only)")

    # Correlation of the headline vs candidate diversifier peers
    peers = {
        "cs_momentum(same_univ)": csm_rets,
        "equal_weight_basket": ew_rets,
        "SPY_BH": spy_ret,
    }
    print("\n  Correlation of headline OOS with peers (daily, common dates):")
    for name, series in peers.items():
        joined = pd.concat([headline_rets, series], axis=1, join="inner").dropna()
        joined.columns = ["headline", name]
        corr = float(joined.corr().iloc[0, 1])
        print(f"    corr(headline, {name}) = {corr:+.3f}")

    # ------ FINAL VERDICT ------------------------------------------------
    print("\n---- Final verdict against acceptance criteria ----")
    all_folds_nonneg = all(np.array(per_fold_sr) >= 0)
    worst_fold = float(np.nanmin(per_fold_sr))
    net_2x = res_on_2x.sharpe
    reg_2022 = regime_table(headline_rets)
    reg_2022_row = reg_2022[reg_2022["regime"].str.startswith("rates")]
    r2022_ret = float(reg_2022_row["cum_return"].iloc[0]) if len(reg_2022_row) else float("nan")

    print(
        f"  headline basket 5-fold OOS Sharpe        = {headline_res.sharpe:+.2f}  (need >=1.0 for standalone alpha)"
    )
    print(f"  worst per-fold Sharpe                    = {worst_fold:+.2f}  (need >=0)")
    print(
        f"  net @ 2x cost (10bps)                    = {net_2x:+.2f}  (need positive to survive doubled cost)"
    )
    print(f"  all 5 folds non-negative                 = {all_folds_nonneg}")
    print(f"  2022 regime cumulative return            = {r2022_ret:+.1%}")

    print("\nDONE.")


if __name__ == "__main__":
    main()
