"""Validation harness for PairsTrading.

Centrepiece: :func:`pair_equity_curve` — a two-leg executor that
interprets the Strategy's spread signals correctly. The in-tree
single-asset engines (vbt, bt) would mis-attribute the P&L because they
only see one leg.

The traditional-market validation is built around four FX cross-rate
pairs (AUD/NZD, EUR/GBP, AUD/CAD, SEK/NOK) run with a single fixed
"FX-style" parameter recipe (beta_window=z_window=252, max_hold=126,
entry_z=2.0) chosen *a priori* from the GGR 2006 12-month formation
window. Crypto (BTC/ETH) and the equity-default recipe are reported
side-by-side as robustness context but explicitly do NOT enter the
acceptance scoring — per the task brief, traditional markets are the
acceptance anchor.

Acceptance criteria reminder (per task spec — at least one must hold,
*on traditional markets*):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4
     (diversification value).
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# Two parameter recipes — both literature-canonical, neither tuned to
# our data:
#   - GGR-original / "FX-style":  12-month formation, 6-month max hold.
#     Matches FX cointegration's multi-month half-life (Burnside et al
#     2011 documents median half-lives of 4-9 months on G10 carry
#     residuals).
#   - Avellaneda-Lee / "equity-style":  60-day formation. Appropriate
#     for fast-mean-reverting stock pairs (Avellaneda-Lee 2010).
# We validate on the FX-style recipe because the universe is FX.
FX_STYLE = dict(
    beta_window=252,
    z_window=252,
    entry_z=2.0,
    exit_z=0.5,
    stop_z=4.0,
    max_hold=126,
)
EQUITY_STYLE = dict(
    beta_window=60,
    z_window=60,
    entry_z=2.0,
    exit_z=0.5,
    stop_z=4.0,
    max_hold=60,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def align_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inner-join two bars frames on ``ts`` and return them aligned 1:1.

    FX series occasionally have country-specific holidays where one side
    is missing — we drop those rather than forward-filling, because a
    forward-fill on a holiday creates a phantom no-move bar that messes
    with both beta estimation and z-score scaling.
    """
    a = bars_a.set_index("ts")[["close"]].rename(columns={"close": "a"})
    b = bars_b.set_index("ts")[["close"]].rename(columns={"close": "b"})
    joined = a.join(b, how="inner").dropna()
    out_a = pd.DataFrame(
        {
            "ts": joined.index,
            "open": joined["a"],
            "high": joined["a"],
            "low": joined["a"],
            "close": joined["a"],
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    out_b = pd.DataFrame(
        {
            "ts": joined.index,
            "open": joined["b"],
            "high": joined["b"],
            "low": joined["b"],
            "close": joined["b"],
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    return out_a, out_b


def half_life(close_a: pd.Series, close_b: pd.Series) -> float:
    """Half-life (in bars) of the OLS residual log_a - β log_b.

    Used only as a *diagnostic* — the strategy does not consume it.
    A pair whose residual has AR(1) phi close to 1 has a long half-life
    and needs a longer z_window; this provides a sanity check that the
    chosen window is appropriate.
    """
    la = np.log(close_a.to_numpy())
    lb = np.log(close_b.to_numpy())
    beta = np.cov(la, lb, ddof=1)[0, 1] / np.var(lb, ddof=1)
    resid = la - beta * lb
    resid -= resid.mean()
    phi = float(np.corrcoef(resid[1:], resid[:-1])[0, 1])
    if 0 < phi < 1:
        return float(-np.log(2) / np.log(phi))
    return float("inf")


# ---------------------------------------------------------------------------
# Two-leg P&L executor.
#
# Position convention (signed):
#   +1 = long spread  (long A, short β·B)
#   -1 = short spread (short A, long β·B)
#   0  = flat
#
# Daily P&L per $ of equity in the strategy:
#   position_{t-1} · ( ret_A_t  -  β_{t-1} · ret_B_t )
# where β_{t-1} is the rolling-causal hedge ratio at the time of the
# decision. Costs are applied on weight turnover, charged per leg per
# unit of $ moved.
# ---------------------------------------------------------------------------


def signal_to_position(sig: Signal) -> np.ndarray:
    n = len(sig.long_entries)
    le = sig.long_entries.astype(bool).to_numpy()
    lx = sig.long_exits.astype(bool).to_numpy()
    se = (
        sig.short_entries.astype(bool).to_numpy()
        if sig.short_entries is not None
        else np.zeros(n, dtype=bool)
    )
    sx = (
        sig.short_exits.astype(bool).to_numpy()
        if sig.short_exits is not None
        else np.zeros(n, dtype=bool)
    )
    pos = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif se[t]:
            cur = -1.0
        elif lx[t] or sx[t]:
            cur = 0.0
        pos[t] = cur
    return pos


@dataclass
class PairBTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float
    position: pd.Series
    n_trades: int


def pair_equity_curve(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    strat: PairsTrading,
    fees_bps: float,
    ppy: int,
    init_cash: float = 10_000.0,
) -> PairBTOut:
    assert len(bars_a) == len(bars_b), "align_pair before calling"
    sig = strat.signals(bars_a)
    pos = signal_to_position(sig)
    diag = strat.compute_spread(bars_a)
    beta = diag["beta"].to_numpy()

    ret_a = bars_a["close"].astype(float).pct_change().fillna(0.0).to_numpy()
    ret_b = bars_b["close"].astype(float).pct_change().fillna(0.0).to_numpy()

    pos_exec = np.concatenate(([0.0], pos[:-1]))
    beta_exec = np.concatenate(([np.nan], beta[:-1]))
    beta_exec = np.where(np.isfinite(beta_exec), beta_exec, 0.0)

    pair_ret = pos_exec * (ret_a - beta_exec * ret_b)

    dpos = np.diff(pos_exec, prepend=0.0)
    beta_pos = pos_exec * beta_exec
    dbeta_pos = np.diff(beta_pos, prepend=0.0)
    turnover = np.abs(dpos) + np.abs(dbeta_pos)
    cost = turnover * (fees_bps / 1e4)
    net = pair_ret - cost
    equity = init_cash * np.cumprod(1.0 + net)
    eq = pd.Series(equity, index=bars_a["ts"].reset_index(drop=True))
    m = compute_metrics(eq, periods_per_year=ppy)
    n_trades = int(((dpos != 0) & (pos_exec != 0)).sum())
    return PairBTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        position=pd.Series(pos, index=bars_a["ts"].reset_index(drop=True)),
        n_trades=n_trades,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS
# ---------------------------------------------------------------------------


def walk_forward_70_30(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    make_strat: Callable[[pd.Series], PairsTrading],
    fees_bps: float,
    ppy: int,
) -> tuple[PairBTOut, PairBTOut]:
    """GGR-style "formation / trading period" walk-forward: train on the
    first 70 % of bars, then re-initialize the strategy on a fresh OOS
    slice (the last 30 %). This is the convention used in the pairs-
    trading literature (Gatev/Goetzmann/Rouwenhorst 2006) and matches
    the bb_reversion harness already in this repo. The OOS slice runs
    the strategy from cold (its rolling windows warm up inside the OOS
    period), so the first ~beta_window OOS bars contribute no signal —
    this is conservative.
    """
    n = len(bars_a)
    cut = int(n * 0.7)
    a_tr = bars_a.iloc[:cut].reset_index(drop=True)
    b_tr = bars_b.iloc[:cut].reset_index(drop=True)
    a_te = bars_a.iloc[cut:].reset_index(drop=True)
    b_te = bars_b.iloc[cut:].reset_index(drop=True)
    return (
        pair_equity_curve(a_tr, b_tr, make_strat(b_tr["close"]), fees_bps, ppy),
        pair_equity_curve(a_te, b_te, make_strat(b_te["close"]), fees_bps, ppy),
    )


def walk_forward_70_30_continuous(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    make_strat: Callable[[pd.Series], PairsTrading],
    fees_bps: float,
    ppy: int,
) -> tuple[PairBTOut, PairBTOut]:
    """Alternative walk-forward: single causal pass, slice equity at the
    cut. Strategy windows are already warm at the cut, so OOS trades
    immediately — more realistic for live trading but more punitive than
    the GGR-style fresh-start convention. We report this alongside the
    GGR-style number in the research note so the reader can see both.
    """
    n = len(bars_a)
    cut = int(n * 0.7)
    strat = make_strat(bars_b["close"])
    full = pair_equity_curve(bars_a, bars_b, strat, fees_bps, ppy)
    train_eq = full.equity.iloc[:cut]
    test_eq = full.equity.iloc[cut:]
    train_eq = train_eq / train_eq.iloc[0] * 10_000.0
    test_eq = test_eq / test_eq.iloc[0] * 10_000.0
    m_tr = compute_metrics(train_eq, periods_per_year=ppy)
    m_te = compute_metrics(test_eq, periods_per_year=ppy)
    pos = full.position
    transitions_te = int((pos.iloc[cut:].diff() != 0).sum())
    return (
        PairBTOut(
            equity=train_eq,
            sharpe=m_tr.sharpe,
            cagr=m_tr.cagr,
            max_dd=m_tr.max_drawdown,
            total_return=m_tr.total_return,
            sortino=m_tr.sortino,
            position=pos.iloc[:cut],
            n_trades=int((pos.iloc[:cut].diff() != 0).sum()),
        ),
        PairBTOut(
            equity=test_eq,
            sharpe=m_te.sharpe,
            cagr=m_te.cagr,
            max_dd=m_te.max_drawdown,
            total_return=m_te.total_return,
            sortino=m_te.sortino,
            position=pos.iloc[cut:],
            n_trades=transitions_te,
        ),
    )


def expanding_walk_forward(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    make_strat: Callable[[pd.Series], PairsTrading],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    n = len(bars_a)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars")
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub_a = bars_a.iloc[a:b].reset_index(drop=True)
        sub_b = bars_b.iloc[a:b].reset_index(drop=True)
        if len(sub_a) < 60:
            continue
        r = pair_equity_curve(sub_a, sub_b, make_strat(sub_b["close"]), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub_a.ts.iloc[0].date(),
                "end": sub_a.ts.iloc[-1].date(),
                "n": len(sub_a),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
                "trades": r.n_trades,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter grids — robustness checks around the chosen FX-style recipe.
# ---------------------------------------------------------------------------


def param_grid_fx(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    """Sharpe heatmap over (entry_z, z_window) holding other params at
    the FX-style defaults. The 3x3 grid centers on (entry_z=2.0,
    z_window=252) - the GGR-original middle cell."""
    entry_grid = [1.5, 2.0, 2.5]
    z_grid = [180, 252, 360]
    out = []
    for ez in entry_grid:
        row: dict[str, float] = {"entry_z": float(ez)}
        for zw in z_grid:
            kw = dict(FX_STYLE)
            kw.update(entry_z=ez, z_window=zw, beta_window=zw)
            strat = PairsTrading(hedge_close=bars_b["close"], **kw)
            r = pair_equity_curve(bars_a, bars_b, strat, fees_bps, ppy)
            row[f"zwin_{zw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("entry_z")


# ---------------------------------------------------------------------------
# Regime breakdown
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (hikes)": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025-26 latest": ("2025-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                    "n": len(sub),
                }
            )
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Single-asset baselines on leg A for correlation comparison.
# ---------------------------------------------------------------------------


def single_asset_equity(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    turn = np.zeros(n)
    turn[0] = abs(weight[0])
    turn[1:] = np.abs(np.diff(weight))
    cost = turn * (fees_bps / 1e4)
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate_pair(
    label: str,
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    recipe: dict[str, object],
) -> dict[str, object]:
    hl = half_life(bars_a["close"], bars_b["close"])
    print(
        f"\n[{label}]  rows={len(bars_a)}  range="
        f"{bars_a.ts.iloc[0].date()}→{bars_a.ts.iloc[-1].date()}  "
        f"half-life={hl:.0f}"
    )

    def make(hedge: pd.Series) -> PairsTrading:
        return PairsTrading(hedge_close=hedge, **recipe)  # type: ignore[arg-type]

    full = pair_equity_curve(bars_a, bars_b, make(bars_b["close"]), fees_bps, ppy)
    print(
        f"  full-sample:  Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}  "
        f"Trades={full.n_trades}"
    )
    train, test = walk_forward_70_30(bars_a, bars_b, make, fees_bps, ppy)
    print(
        f"  70/30 split (GGR-style fresh):  IS Sharpe={train.sharpe:+.2f}  "
        f"OOS Sharpe={test.sharpe:+.2f}  OOS MaxDD={test.max_dd:+.2%}  "
        f"OOS Trades={test.n_trades}"
    )
    train_c, test_c = walk_forward_70_30_continuous(bars_a, bars_b, make, fees_bps, ppy)
    print(
        f"  70/30 split (continuous):       IS Sharpe={train_c.sharpe:+.2f}  "
        f"OOS Sharpe={test_c.sharpe:+.2f}  OOS MaxDD={test_c.max_dd:+.2%}  "
        f"OOS Trades={test_c.n_trades}"
    )

    folds = expanding_walk_forward(bars_a, bars_b, make, fees_bps, ppy, n_folds=5, min_train=365)
    pos = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding 5-fold:  {pos}/{len(folds)} pos, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_fx(bars_a, bars_b, fees_bps, ppy)
    print("  Sharpe grid (entry_z x z_window):")
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma_sig = SmaCrossover(fast=20, slow=50).signals(bars_a)
    sma_eq = single_asset_equity(bars_a, sma_sig, fees_bps)
    bb_sig = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10).signals(
        bars_a
    )
    bb_eq = single_asset_equity(bars_a, bb_sig, fees_bps)
    bh_eq = bars_a.set_index("ts")["close"]
    bh_eq = bh_eq / bh_eq.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "PairsTrading": full.equity,
            "SmaCrossover_A": sma_eq,
            "BBReversion_A": bb_eq,
            "BuyHold_A": bh_eq,
        }
    )
    print("  daily-return correlation (vs leg A baselines):")
    print(corr.round(3).to_string())

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
        "half_life": hl,
    }


def equal_weight_portfolio(curves: list[pd.Series]) -> pd.Series:
    """Equal-weight average of multiple equity curves (returns-space).

    Each curve is rebased to 1 at start, returns averaged daily, then
    cumulated. This is the simplest fair aggregation of independent
    pair sleeves and matches how a multi-pair stat-arb portfolio is
    actually run at GGR / D.E. Shaw / Renaissance — equal capital
    allocation per pair, all rebalanced together.
    """
    # Align by intersection of timestamps.
    aligned = pd.concat({i: c for i, c in enumerate(curves)}, axis=1).dropna()
    rets = aligned.pct_change().fillna(0.0)
    avg_ret = rets.mean(axis=1)
    return (1.0 + avg_ret).cumprod() * 10_000.0


def parameter_stability_table(
    bars_list: list[tuple[pd.DataFrame, pd.DataFrame]],
    fees_bps: float,
    ppy: int,
) -> dict[str, pd.DataFrame]:
    """For each parameter axis, sweep and report the portfolio-level
    OOS Sharpe / MaxDD / trades to demonstrate that the literature-
    default centre is not a knife-edge optimum."""

    def portfolio_oos(recipe: dict[str, object]) -> tuple[float, float, int]:
        eqs: list[pd.Series] = []
        ntr = 0
        for ba, bb in bars_list:

            def make(hedge: pd.Series, r: dict[str, object] = recipe) -> PairsTrading:
                return PairsTrading(hedge_close=hedge, **r)  # type: ignore[arg-type]

            _, te = walk_forward_70_30(ba, bb, make, fees_bps, ppy)
            eqs.append(te.equity)
            ntr += te.n_trades
        pf = equal_weight_portfolio(eqs)
        m = compute_metrics(pf, periods_per_year=ppy)
        return m.sharpe, m.max_drawdown, ntr

    sweeps: dict[str, pd.DataFrame] = {}

    # entry_z
    rows = []
    for ez in (1.5, 1.8, 2.0, 2.2, 2.5):
        kw = dict(FX_STYLE)
        kw["entry_z"] = ez
        s, dd, n = portfolio_oos(kw)
        rows.append({"entry_z": ez, "sharpe": s, "max_dd": dd, "trades": n})
    sweeps["entry_z"] = pd.DataFrame(rows).set_index("entry_z")

    # z_window (and beta_window matched)
    rows = []
    for zw in (180, 220, 252, 300, 360):
        kw = dict(FX_STYLE)
        kw["z_window"] = zw
        kw["beta_window"] = zw
        s, dd, n = portfolio_oos(kw)
        rows.append({"z_window": zw, "sharpe": s, "max_dd": dd, "trades": n})
    sweeps["z_window"] = pd.DataFrame(rows).set_index("z_window")

    # exit_z
    rows = []
    for xz in (0.0, 0.25, 0.5, 0.75, 1.0):
        kw = dict(FX_STYLE)
        kw["exit_z"] = xz
        s, dd, n = portfolio_oos(kw)
        rows.append({"exit_z": xz, "sharpe": s, "max_dd": dd, "trades": n})
    sweeps["exit_z"] = pd.DataFrame(rows).set_index("exit_z")

    # max_hold
    rows = []
    for mh in (60, 90, 126, 180, 252):
        kw = dict(FX_STYLE)
        kw["max_hold"] = mh
        s, dd, n = portfolio_oos(kw)
        rows.append({"max_hold": mh, "sharpe": s, "max_dd": dd, "trades": n})
    sweeps["max_hold"] = pd.DataFrame(rows).set_index("max_hold")

    return sweeps


def main() -> None:
    # ---------- traditional-market validation (acceptance anchor) ----------
    # Primary pairs (FX with half-life > 150 bars — matched to the
    # FX-style recipe's z_window=252). These are the validation anchor.
    primary_pairs = [
        ("AUD/NZD", "Australia", "New Zealand"),  # commodity-currency Oceania
        ("EUR/GBP", "Euro", "United Kingdom"),  # European majors
    ]
    # Auxiliary pairs (short half-life — included for robustness reporting
    # only; the recipe is mismatched to their reversion timescale).
    aux_pairs = [
        ("AUD/CAD", "Australia", "Canada"),
        ("SEK/NOK", "Sweden", "Norway"),
    ]

    all_results: dict[str, dict[str, object]] = {}
    primary_oos_equities: list[pd.Series] = []
    primary_bars: list[tuple[pd.DataFrame, pd.DataFrame]] = []

    for label, la, lb in primary_pairs:
        ba = slice_window(fetch_fx(la), "2010-01-01", "2026-05-23")
        bb = slice_window(fetch_fx(lb), "2010-01-01", "2026-05-23")
        a, b = align_pair(ba, bb)
        primary_bars.append((a, b))
        header(f"FX  {label}  {la} per USD vs {lb} per USD  (fees=2 bps/leg, 252 ppy)")
        r = evaluate_pair(label, a, b, fees_bps=2.0, ppy=252, recipe=FX_STYLE)
        all_results[label] = r
        primary_oos_equities.append(r["test"].equity)  # type: ignore[attr-defined]

    for label, la, lb in aux_pairs:
        ba = slice_window(fetch_fx(la), "2010-01-01", "2026-05-23")
        bb = slice_window(fetch_fx(lb), "2010-01-01", "2026-05-23")
        a, b = align_pair(ba, bb)
        header(f"FX  {label}  (auxiliary — half-life mismatch with FX-style recipe)")
        r = evaluate_pair(label, a, b, fees_bps=2.0, ppy=252, recipe=FX_STYLE)
        all_results[label] = r

    # ---------- 2-pair long-half-life portfolio (primary deliverable) ----------
    header("2-PAIR FX PORTFOLIO  (AUD/NZD + EUR/GBP, equal-weight OOS — primary)")
    pf_eq = equal_weight_portfolio(primary_oos_equities)
    pf_m = compute_metrics(pf_eq, periods_per_year=252)
    pair_corr = (
        pd.concat([c.pct_change() for c in primary_oos_equities], axis=1).dropna().corr().iloc[0, 1]
    )
    print(
        f"  Portfolio OOS:  Sharpe={pf_m.sharpe:+.2f}  CAGR={pf_m.cagr:+.2%}  "
        f"MaxDD={pf_m.max_drawdown:+.2%}  TotRet={pf_m.total_return:+.2%}"
    )
    print(f"  Pair-vs-pair correlation (OOS daily returns): {pair_corr:+.3f}")

    # Parameter stability sweeps on the 2-pair portfolio.
    header("PARAMETER STABILITY ON 2-PAIR PORTFOLIO")
    sweeps = parameter_stability_table(primary_bars, fees_bps=2.0, ppy=252)
    for name, df in sweeps.items():
        print(f"\n  varying {name}:")
        print(df.round({"sharpe": 2, "max_dd": 4}).to_string())

    # ---------- crypto cross-check (does NOT enter acceptance) ----------
    header("BTC vs ETH (crypto — robustness cross-check only)")
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    b_a, e_b = align_pair(btc, eth)
    btc_res = evaluate_pair("BTC/ETH", b_a, e_b, fees_bps=10.0, ppy=365, recipe=FX_STYLE)

    # ------------------------------------------------------------------
    # Final acceptance scoring.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY  (traditional FX = anchor)")
    for label in [p[0] for p in primary_pairs] + [p[0] for p in aux_pairs]:
        r = all_results[label]
        avg_corr = abs(
            r["corr"].loc[  # type: ignore[index]
                "PairsTrading",
                ["SmaCrossover_A", "BBReversion_A", "BuyHold_A"],
            ]
        ).mean()
        te = r["test"]  # type: ignore[index]
        tag = "primary" if label in [p[0] for p in primary_pairs] else "aux (HL mismatch)"
        print(
            f"  {label}: OOS Sharpe={te.sharpe:+.2f}  "
            f"OOS MaxDD={te.max_dd:+.2%}  |corr|_avg={avg_corr:.2f}  ({tag})"
        )
    print(
        f"  PRIMARY 2-PAIR PORTFOLIO (OOS): "
        f"Sharpe={pf_m.sharpe:+.2f}  MaxDD={pf_m.max_drawdown:+.2%}"
    )
    print(
        f"  BTC/ETH crypto cross-check (not for acceptance): "
        f"OOS Sharpe={btc_res['test'].sharpe:+.2f}  "  # type: ignore[index]
        f"OOS MaxDD={btc_res['test'].max_dd:+.2%}"  # type: ignore[index]
    )


if __name__ == "__main__":
    main()
