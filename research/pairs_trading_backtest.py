"""Out-of-sample backtest for the PairsTrading cointegration strategy.

Run:  uv run python research/pairs_trading_backtest.py

Verdict (2026-05-28): REJECTED on traditional markets. Classic z-score pairs
trading on liquid large-cap US equities over 2013-2018 has no out-of-sample
edge — gross-of-cost Sharpe is already ~ -0.3 (the signal does not work), and
realistic 5 bps round-trip costs push the net portfolio Sharpe to ~ -0.8,
negative in every parameter set and every walk-forward fold. This reproduces
the well-documented decay of simple pairs trading after ~2003 (Do & Faff,
2010, "Does Simple Pairs Trading Still Work?"). Full discussion:
research/rejected/pairs_trading.md.

Market discipline note: the only daily individual-equity panel reachable from
the sandbox is 2013-2018 (plotly/datasets), so the 2022 bear and 2023-2025
regimes cannot be tested. This was NOT backfilled with crypto — a crypto-only
"pass" would violate the market-selection discipline. The traditional-market
result decides the verdict, and it is a clear reject.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from data_loader import sp500_close_panel

from quant.strategy.pairs_trading import PairsTrading

warnings.filterwarnings("ignore")

# Pre-registered, economically-motivated pairs (same industry). Fixing the
# candidate set up front — rather than scanning all 505*504/2 combinations —
# is what keeps this honest: it avoids mining spurious cointegration out of
# multiple comparisons. Selection among these is done on TRAIN only.
PAIRS: list[tuple[str, str]] = [
    ("KO", "PEP"),  # beverages
    ("V", "MA"),  # card networks
    ("HD", "LOW"),  # home improvement
    ("XOM", "CVX"),  # integrated oil
    ("GS", "MS"),  # investment banks
    ("DUK", "SO"),  # utilities
    ("C", "BAC"),  # money-center banks
    ("USB", "PNC"),  # regional banks
    ("WMT", "TGT"),  # big-box retail
    ("UPS", "FDX"),  # parcel logistics
    ("CME", "ICE"),  # exchanges
    ("PG", "CL"),  # household staples
    ("SLB", "HAL"),  # oil services
    ("MET", "PRU"),  # life insurers
]

FEE = 5 / 1e4  # 5 bps per unit gross traded (US equity, round-trip-esque)
PERIODS = 252


def pair_returns(y: pd.Series, x: pd.Series, strat: PairsTrading, fee: float = FEE) -> pd.Series:
    """Dollar-neutral daily return of one pair: long $w_y of Y, short $w_x of X,
    with w_y + w_x = 1 (gross = 1). Position decided at t-1 (causal), earns
    t's leg returns; costs charged on position changes."""
    bars = pd.DataFrame({"ts": y.index, "y": y.to_numpy(), "x": x.to_numpy()})
    f = strat.frame(bars)
    state = f["state"].to_numpy()
    beta = f["beta"].to_numpy()
    ry = y.pct_change(fill_method=None).to_numpy()
    rx = x.pct_change(fill_method=None).to_numpy()
    r = np.zeros(len(state))
    prev = 0.0
    for t in range(1, len(state)):
        b = beta[t - 1]
        if not np.isfinite(b) or b <= 0:
            continue
        wy = 1.0 / (1.0 + b)
        wx = b / (1.0 + b)
        pos = state[t - 1]
        r[t] = pos * (wy * ry[t] - wx * rx[t]) - abs(pos - prev) * fee
        prev = pos
    return pd.Series(r, index=y.index)


def sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(PERIODS)) if r.std() > 0 else 0.0


def max_dd(r: pd.Series) -> float:
    eq = (1 + r.fillna(0)).cumprod()
    return float((eq / eq.cummax() - 1).min())


def half_life(y: pd.Series, x: pd.Series) -> float:
    """OU half-life of the log-spread; the train-window selection screen."""
    ly, lx = np.log(y), np.log(x)
    beta = np.polyfit(lx, ly, 1)[0]
    s = ly - beta * lx
    ds = s.diff().dropna()
    sl = s.shift(1).dropna()[ds.index]
    rho = np.polyfit(sl, ds, 1)[0]
    return float(-np.log(2) / np.log(1 + rho)) if rho < 0 else np.inf


def portfolio(rets: dict[str, pd.Series]) -> pd.Series:
    return pd.concat(rets.values(), axis=1).mean(axis=1)


def main() -> None:
    wide = sp500_close_panel()
    pairs = [(a, b) for a, b in PAIRS if a in wide.columns and b in wide.columns]
    print(f"panel {wide.shape}  {wide.index[0].date()} → {wide.index[-1].date()}")
    print(f"{len(pairs)} economic pairs\n")

    strat = PairsTrading(
        beta_window=60, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=30
    )

    # ---- Train/test 70/30, selection on train (half-life in [5, 60] bars) ----
    split = int(len(wide) * 0.70)
    train, test = wide.iloc[:split], wide.iloc[split:]
    print(
        f"TRAIN {train.index[0].date()}..{train.index[-1].date()}  "
        f"TEST {test.index[0].date()}..{test.index[-1].date()}\n"
    )
    print(f"{'pair':10s} {'hl_train':>8s} {'IS_Shp':>7s} {'OOS_Shp':>8s}  sel")
    selected: list[tuple[str, str]] = []
    oos: dict[str, pd.Series] = {}
    for a, b in pairs:
        yt, xt = train[a].dropna(), train[b].dropna()
        idx = yt.index.intersection(xt.index)
        hl = half_life(yt[idx], xt[idx])
        r_is = pair_returns(train[a], train[b], strat)
        r_oos = pair_returns(test[a], test[b], strat)
        keep = 5 <= hl <= 60
        if keep:
            selected.append((a, b))
            oos[f"{a}/{b}"] = r_oos
        print(
            f"{a + '/' + b:10s} {hl:8.1f} {sharpe(r_is):7.2f} {sharpe(r_oos):8.2f}  "
            f"{'*' if keep else ''}"
        )

    port = portfolio(oos)
    print(f"\nOOS equal-weight portfolio ({len(selected)} selected pairs):")
    print(
        f"  Sharpe={sharpe(port):.2f}  MaxDD={max_dd(port):.1%}  totret={(1 + port).prod() - 1:.1%}"
    )

    # ---- Gross vs net (is it a cost problem or a signal problem?) ----
    print("\nFull-sample, all pairs — gross vs net:")
    for fee, lbl in [(0.0, "gross"), (FEE, "net 5bps")]:
        full = portfolio({f"{a}/{b}": pair_returns(wide[a], wide[b], strat, fee) for a, b in pairs})
        print(f"  {lbl:9s}: Sharpe={sharpe(full):5.2f}  totret={(1 + full).prod() - 1:6.1%}")

    # ---- Walk-forward (expanding, 5 non-overlapping OOS folds) ----
    print("\nWalk-forward OOS folds (net, all pairs):")
    full_net = portfolio({f"{a}/{b}": pair_returns(wide[a], wide[b], strat) for a, b in pairs})
    nfold = len(full_net) // 6
    for k in range(1, 6):
        seg = full_net.iloc[k * nfold : (k + 1) * nfold]
        print(
            f"  fold {k} {seg.index[0].date()}..{seg.index[-1].date()}: "
            f"Sharpe={sharpe(seg):5.2f}  ret={(1 + seg).prod() - 1:6.1%}"
        )

    # ---- Market-neutrality (the one thing that DOES work) ----
    mkt = wide.pct_change(fill_method=None).mean(axis=1)
    print(
        f"\ncorr(strategy, equal-weight market) = {full_net.corr(mkt):.3f}  "
        "(market-neutral, as designed — but an uncorrelated loser adds no value)"
    )

    # ---- Parameter stability (it is stably bad) ----
    print("\nParameter stability (full-sample net Sharpe):")
    for ez in (1.5, 2.0, 2.5):
        s = PairsTrading(
            beta_window=60, z_window=30, entry_z=ez, exit_z=0.5, stop_z=ez + 2, max_hold=30
        )
        fn = portfolio({f"{a}/{b}": pair_returns(wide[a], wide[b], s) for a, b in pairs})
        print(f"  entry_z={ez}: Sharpe={sharpe(fn):5.2f}")


if __name__ == "__main__":
    main()
