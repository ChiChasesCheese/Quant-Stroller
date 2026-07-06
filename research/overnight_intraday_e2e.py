"""Overnight-vs-intraday decomposition — a strict test against the tightened criteria.

The prior ``research/overnight_intraday.py`` demonstrated the basket-level asymmetry and
sketched a plain overnight-momentum L/S. This script is the rigorous version: three
signal variants (overnight persistence, intraday reversal, and the combined spread), on
two universes (16 broad ETFs and 90 US equities), through the gated ``run_experiment``
chokepoint, with per-fold OOS Sharpe, 2x-cost robustness, regime decomposition,
correlation against a buy-and-hold sleeve, and parameter stability across neighbor
lookbacks — the acceptance checklist the routine now enforces.

The signal path everywhere is:

  score(open, close, lookback) -> dollar-neutral top/bottom-quintile weights, held from
  ``t+1`` close to close (so ``run_experiment``'s built-in shift and truncation gate
  apply as usual, and the intraday session itself is NOT traded).

``uv run python research/overnight_intraday_e2e.py``
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.cross_section import _month_start
from quant.alpha.overnight_intraday import (
    intraday_score,
    overnight_minus_intraday_score,
    overnight_returns,
    overnight_score,
)
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

STORE = CsvBarStore(root="market_data")

# Broad-market and sector ETFs (traditional-market subset that must anchor the headline).
ETF_UNIVERSE: tuple[str, ...] = (
    "SPY", "QQQ", "IWM", "DIA",
    "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY",
    "GLD", "TLT", "DBC",
)  # fmt: skip


def _load_ohlc(symbols: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load the committed daily OHLC panel; drop names with fewer than 500 bars."""
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for t in symbols:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty or len(df) < 500:
            continue
        opens[t] = df.set_index("ts")["open"]
        closes[t] = df.set_index("ts")["close"]
    o = pd.DataFrame(opens).sort_index().astype(float)
    c = pd.DataFrame(closes).sort_index().astype(float)
    common = o.index.intersection(c.index)
    return o.loc[common], c.loc[common]


def _all_us_symbols() -> list[str]:
    return sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())


def _long_short_from_score(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    """Dollar-neutral cross-sectional L/S: long top-quintile, short bottom, equal weight,
    rebalance every bar the score is defined. High score is longed (score convention:
    higher is expected to outperform)."""
    valid = score.notna().sum(axis=1)
    ranks_top = score.rank(axis=1, ascending=False, na_option="bottom")
    ranks_bot = score.rank(axis=1, ascending=True, na_option="bottom")
    k = np.maximum(2, (valid.to_numpy() * frac).astype(int))
    k_ser = pd.Series(k, index=score.index)
    top = ranks_top.le(k_ser, axis=0).astype(float)
    bot = ranks_bot.le(k_ser, axis=0).astype(float)
    w = top.div(k_ser, axis=0) - bot.div(k_ser, axis=0)
    w = w.where(valid >= 4, 0.0).fillna(0.0)  # need enough breadth per bar
    return w


def _monthly_long_short(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    """Same top/bot dollar-neutral picks as ``_long_short_from_score`` but rebalanced only
    on the first trading day of each month (score on that day is used for the whole month).
    Turnover collapses ~20x, so cost sensitivity is orders of magnitude lower — an honest
    cost-defensible variant of the same underlying signal."""
    reb = _month_start(pd.DatetimeIndex(score.index))
    monthly = pd.DataFrame(np.nan, index=score.index, columns=score.columns)
    monthly[reb] = score[reb]
    monthly = monthly.ffill()
    return _long_short_from_score(monthly, frac=frac)


def _long_only_from_score(score: pd.DataFrame, *, frac: float = 0.2) -> pd.DataFrame:
    """Long-only variant (for markets/data where shorting is impractical)."""
    valid = score.notna().sum(axis=1)
    ranks = score.rank(axis=1, ascending=False, na_option="bottom")
    k = np.maximum(1, (valid.to_numpy() * frac).astype(int))
    k_ser = pd.Series(k, index=score.index)
    top = ranks.le(k_ser, axis=0).astype(float)
    w = top.div(k_ser, axis=0)
    return w.where(valid >= 2, 0.0).fillna(0.0)


def _fold_sharpes(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    n_folds: int,
    embargo: int,
    fee: float,
    periods_per_year: int = 252,
) -> list[float]:
    """Per-fold OOS Sharpe on the same purged/embargo split ``run_experiment`` uses."""
    close = bundle["close"]
    rets = close.pct_change(fill_method=None)
    out: list[float] = []
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        cost = w_test.diff().abs().fillna(0.0).sum(axis=1) * fee
        port = (w_test * rets.loc[test]).sum(axis=1) - cost
        eq = (1 + port).cumprod()
        m = compute_metrics(eq, periods_per_year=periods_per_year)
        out.append(float(m.sharpe))
    return out


def _train_test_sharpe(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    frac_train: float = 0.7,
    embargo: int,
    fee: float,
) -> tuple[float, float]:
    """70/30 train/test OOS Sharpe on the test half only. Train Sharpe reported as a diag."""
    close = bundle["close"]
    n = len(close.index)
    cut = int(n * frac_train)
    if cut + embargo >= n:
        raise ValueError("train window leaves no room for test")
    rets = close.pct_change(fill_method=None)
    for label, sl in (("train", slice(0, cut)), ("test", slice(cut + embargo, n))):
        idx = close.index[sl]
        win = {k: v.loc[: idx.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: idx.max()].index).fillna(0.0)
        w_slice = w.loc[idx]
        cost = w_slice.diff().abs().fillna(0.0).sum(axis=1) * fee
        port = (w_slice * rets.loc[idx]).sum(axis=1) - cost
        eq = (1 + port).cumprod()
        m = compute_metrics(eq)
        if label == "train":
            train_s = float(m.sharpe)
        else:
            test_s = float(m.sharpe)
    return train_s, test_s


SIGNALS: dict[str, Callable[..., pd.DataFrame]] = {
    "overnight_persist": overnight_score,
    "intraday_reversal": intraday_score,
    "overnight_minus_intraday": overnight_minus_intraday_score,
}


def _basket_session_summary(open_: pd.DataFrame, close: pd.DataFrame, label: str) -> None:
    """Where does the buy-and-hold return come from? Print per-session Sharpe and annual return."""
    on = overnight_returns(open_, close)
    id_ = close / open_ - 1.0
    total = close.pct_change(fill_method=None)
    print(f"\n[{label}] session decomposition on equal-weight basket ({close.shape[1]} names)")
    for name, r in [
        ("overnight (close->open)", on),
        ("intraday  (open ->close)", id_),
        ("total     (close->close)", total),
    ]:
        bk = r.mean(axis=1).dropna()
        if bk.empty:
            continue
        m = compute_metrics((1 + bk).cumprod())
        ann = float((1 + bk.mean()) ** 252 - 1)
        print(f"  {name:26s}  Sharpe {m.sharpe:+.2f}   ann.return {ann:+.1%}")


def _run_variant(
    *,
    name: str,
    score_fn: Callable[..., pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    lookback: int,
    holding: int,
    fee_bps: float,
    n_trials: int,
    universe_tag: str,
    rebalance: str = "daily",
) -> dict[str, float | str]:
    """Run one signal variant through ``run_experiment`` and print the acceptance table."""
    o, c = bundle["open"], bundle["close"]
    frac = 0.2

    def signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        sc = score_fn(b["open"], b["close"], lookback=lookback)
        if rebalance == "monthly":
            return _monthly_long_short(sc, frac=frac)
        return _long_short_from_score(sc, frac=frac)

    ledger_root = Path("research/ledger")
    res = run_experiment(
        signal,
        {"close": c, "open": o},
        family=f"overnight_intraday_{name}_{universe_tag}",
        lookback=lookback,
        holding=holding,
        n_trials=n_trials,
        fee_bps=fee_bps,
        ledger_root=ledger_root,
        exp_id=f"oi_{name}_{universe_tag}_{lookback}_{holding}_{int(fee_bps)}bps",
    )
    folds = _fold_sharpes(
        signal,
        {"close": c, "open": o},
        n_folds=5,
        embargo=max(lookback, holding),
        fee=fee_bps / 1e4,
    )
    train_s, test_s = _train_test_sharpe(
        signal, {"close": c, "open": o}, embargo=max(lookback, holding), fee=fee_bps / 1e4
    )
    print(
        f"\n  variant {name} | universe {universe_tag} | lookback {lookback} | "
        f"cost {fee_bps:.0f}bps | rebal {rebalance}"
    )
    print(
        f"    verdict {res.verdict}  headline Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"      {g.severity.value.upper():4} {g.name}: {g.message}")
    print(
        f"    5-fold Sharpes: [{', '.join(f'{s:+.2f}' for s in folds)}]  "
        f"worst {min(folds):+.2f}  median {float(np.median(folds)):+.2f}"
    )
    print(f"    70/30 train/test Sharpe: train {train_s:+.2f} -> test {test_s:+.2f}")
    return {
        "variant": name,
        "universe": universe_tag,
        "lookback": lookback,
        "cost_bps": fee_bps,
        "rebalance": rebalance,
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "max_dd": float(res.detail["max_dd"]),
        "worst_fold": float(min(folds)),
        "median_fold": float(np.median(folds)),
        "train_sharpe": train_s,
        "test_sharpe": test_s,
        "oos_returns": res.detail["oos_returns"],
    }


def _regime_and_correlation(rows: list[dict], close_full: pd.DataFrame) -> None:
    """For each variant/universe combo, regime table + correlation with buy-and-hold basket."""
    print("\n=== regime decomposition & correlation vs equal-weight buy-and-hold ===")
    bh = close_full.pct_change(fill_method=None).mean(axis=1)
    for r in rows:
        s = r["oos_returns"].dropna()
        if s.empty:
            continue
        aligned = pd.concat([s, bh], axis=1, join="inner").dropna()
        aligned.columns = ["strat", "bh"]
        corr = float(aligned["strat"].corr(aligned["bh"]))
        rb = regime_breakdown(s)
        print(
            f"\n  {r['variant']:26} | {r['universe']:6} | lb {r['lookback']:>3} "
            f"| cost {r['cost_bps']:>3.0f}bps  corr(vs BH)={corr:+.2f}"
        )
        for reg in ["gfc_2008", "covid_2020", "hike_2022", "full"]:
            if reg not in rb.index:
                continue
            row = rb.loc[reg]
            print(
                f"    {reg:10}: total {row['total_return']:+.1%}  "
                f"Sharpe {row['sharpe']:+.2f}  MaxDD {row['max_drawdown']:+.1%}"
            )


def main() -> None:
    # ---------------------------------------------------------------- part 1: basket decomposition
    all_us = _all_us_symbols()
    o_etf, c_etf = _load_ohlc(list(ETF_UNIVERSE))
    o_all, c_all = _load_ohlc(all_us)
    print(f"ETF universe : {c_etf.shape} names present={list(c_etf.columns)}")
    print(f"Full US universe: {c_all.shape}")

    _basket_session_summary(o_etf, c_etf, "ETFs")
    _basket_session_summary(o_all, c_all, "US-90")

    # ---------------------------------------------------------------- part 2: gated variants
    # Every variant x universe x lookback x cost x rebalance combo is one trial, and the DSR
    # gate charges every combo the FULL sweep size — the honest multiple-testing haircut.
    # 3 variants x 2 universes x 3 lookbacks x 2 cost scenarios x 2 rebals = 72 combos.
    n_trials = 72
    variants = ["overnight_persist", "intraday_reversal", "overnight_minus_intraday"]
    lookbacks = [10, 21, 42]

    rows: list[dict] = []
    for uni_tag, (o, c) in (("etf", (o_etf, c_etf)), ("us90", (o_all, c_all))):
        for vname in variants:
            for lb in lookbacks:
                for fee_bps in (5.0, 10.0):
                    for rebal in ("daily", "monthly"):
                        row = _run_variant(
                            name=vname,
                            score_fn=SIGNALS[vname],
                            bundle={"open": o, "close": c},
                            lookback=lb,
                            holding=5 if rebal == "daily" else 21,
                            fee_bps=fee_bps,
                            n_trials=n_trials,
                            universe_tag=uni_tag,
                            rebalance=rebal,
                        )
                        rows.append(row)

    # ---------------------------------------------------------------- part 3: summary + accept check
    print("\n\n=== summary across all runs (sorted by test-fold Sharpe) ===")
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "oos_returns"} for r in rows])
    df = df.sort_values("test_sharpe", ascending=False).reset_index(drop=True)
    print(df.to_string(index=False))

    # criterion I.1: basket 5-fold OOS Sharpe >= 1.0 AND worst-fold >= 0 AND MaxDD <= 30%
    # criterion I.2: basket OOS Sharpe >= 0.5 net, corr(with BH) < 0.4 (real diversifier)
    # criterion II守门: not from single-name pick, 2x-cost survival, no blacklisted names
    print("\n=== acceptance check (strict routine criteria) ===")
    passing = df[(df["sharpe"] >= 1.0) & (df["worst_fold"] >= 0.0) & (df["max_dd"] >= -0.30)]
    print(f"  criterion I.1 (basket Sharpe>=1.0, worst-fold>=0, MaxDD<=30%): {len(passing)} rows")
    if not passing.empty:
        print(passing.to_string(index=False))

    # part 4: regime + correlation (top-4 by test Sharpe to keep output tractable)
    top = sorted(rows, key=lambda r: r["test_sharpe"], reverse=True)[:6]
    _regime_and_correlation(top, c_all)

    # part 5: parameter stability (variance across neighbour lookbacks at baseline cost)
    print("\n=== parameter stability (neighbouring lookbacks, 10bps, monthly rebal) ===")
    for uni_tag in ("etf", "us90"):
        for vname in variants:
            triple = [
                r
                for r in rows
                if r["universe"] == uni_tag
                and r["variant"] == vname
                and abs(r["cost_bps"] - 10.0) < 1e-6
                and r["rebalance"] == "monthly"
            ]
            triple.sort(key=lambda r: r["lookback"])
            if len(triple) < 3:
                continue
            best = max(t["sharpe"] for t in triple)
            worst = min(t["sharpe"] for t in triple)
            span = f"{worst:+.2f} -> {best:+.2f}"
            dev = abs(best - worst) / abs(best) * 100 if abs(best) > 1e-6 else float("nan")
            print(
                f"  {vname:26} | {uni_tag:6} : "
                f"lookbacks 10/21/42 Sharpes "
                f"[{triple[0]['sharpe']:+.2f}, {triple[1]['sharpe']:+.2f}, {triple[2]['sharpe']:+.2f}]"
                f"  span {span}  best-worst dev {dev:.0f}%"
            )


if __name__ == "__main__":
    main()
