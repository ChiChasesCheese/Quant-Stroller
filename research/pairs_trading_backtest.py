"""Validation harness for the cointegration pairs-trading strategy.

Runs the full acceptance battery the research task demands, on *traditional*
markets only (US equities primary, FX majors as cross-check):

  1. Cointegration screen on economically-linked pairs (in-sample only).
  2. Dollar-neutral two-leg backtest with realistic costs.
  3. Walk-forward / OOS: a single 70/30 split and a 5-fold expanding window,
     re-estimating the hedge ratio on each training block (no look-ahead).
  4. Parameter-stability grid (Sharpe across neighbouring entry_z / lookback).
  5. Regime breakdown of the OOS returns.
  6. Correlation of the pairs OOS returns against long-biased strategies
     (SMA crossover, BBReversion) and buy-and-hold, on the same assets.

Run: ``uv run python research/pairs_trading_backtest.py``
"""

from __future__ import annotations

import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pairs_data import aligned_closes, get_equity, get_fx

from quant.alpha.cointegration import adf_tstat, half_life, hedge_ratio
from quant.backtest.metrics import compute_metrics
from quant.strategy.pairs_trading import PairsTradingStrategy

warnings.filterwarnings("ignore")

PPY = 252  # daily traditional-market annualization

# Economically-linked candidate pairs (same sector / shared driver).
EQUITY_PAIRS = [
    ("XOM", "CVX"),  # integrated oil majors
    ("KO", "PEP"),  # beverages
    ("JPM", "GS"),  # money-center / investment banks
    ("DUK", "SO"),  # regulated electric utilities
    ("MA", "V"),  # card networks
    ("HD", "LOW"),  # home-improvement retail
    ("UPS", "FDX"),  # parcel logistics
    ("WFC", "USB"),  # commercial banks
    ("CAT", "DE"),  # heavy machinery
    ("MCD", "YUM"),  # quick-service restaurants
]
FX_PAIRS = [
    ("EURUSD", "GBPUSD"),  # anti-USD European majors
    ("AUDUSD", "USDCAD"),  # commodity dollars (USDCAD inverted by hedge ratio)
]


@dataclass
class PnL:
    equity: pd.Series
    net: pd.Series
    pos: pd.Series
    n_trades: int


def _spread_bars(panel: pd.DataFrame, beta: float) -> pd.DataFrame:
    """Build a canonical bars frame whose ``close`` is the log spread."""
    sp = np.log(panel["a"]) - beta * np.log(panel["b"])
    return pd.DataFrame(
        {
            "ts": panel.index,
            "open": sp.to_numpy(),
            "high": sp.to_numpy(),
            "low": sp.to_numpy(),
            "close": sp.to_numpy(),
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def pairs_pnl(
    panel: pd.DataFrame,
    beta: float,
    strat: PairsTradingStrategy,
    cost_bps: float,
) -> PnL:
    """Dollar-neutral two-leg P&L for a fixed hedge ratio.

    Long spread = +a in asset a, -beta*a in asset b, with a = 1/(1+|beta|) so
    gross exposure is 1. Position decided at close t is executed at t+1 (one-bar
    lag). Cost = cost_bps on each unit of gross turnover (a full 0->1 rotation
    trades gross 1; a round trip therefore pays 2*cost_bps).
    """
    bars = _spread_bars(panel, beta)
    pos = strat.target_position(bars)
    pos.index = panel.index
    exposure = pos.shift(1).fillna(0.0)

    r_a = panel["a"].pct_change().fillna(0.0)
    r_b = panel["b"].pct_change().fillna(0.0)
    a_norm = 1.0 / (1.0 + abs(beta))
    gross_ret = exposure * a_norm * (r_a - beta * r_b)

    turnover = exposure.diff().abs().fillna(exposure.abs())
    cost = turnover * (cost_bps / 10_000.0)
    net = gross_ret - cost
    equity = (1.0 + net).cumprod()
    n_trades = int((turnover > 0).sum())
    return PnL(equity=equity, net=net, pos=pos, n_trades=n_trades)


def screen(panel: pd.DataFrame, train_frac: float = 0.7) -> dict[str, float]:
    """In-sample cointegration diagnostics on the training block only."""
    n = int(len(panel) * train_frac)
    tr = panel.iloc[:n]
    la, lb = np.log(tr["a"]), np.log(tr["b"])
    alpha, beta = hedge_ratio(la, lb)
    sp = la - (alpha + beta * lb)
    return {
        "beta": beta,
        "corr": float(np.corrcoef(la, lb)[0, 1]),
        "adf_t": adf_tstat(sp, lags=1),
        "half_life": half_life(sp),
    }


def split_oos(
    panel: pd.DataFrame, strat: PairsTradingStrategy, cost_bps: float, train_frac: float = 0.7
) -> PnL:
    """70/30 split: fit beta on train, trade the held-out 30% out of sample."""
    n_tr = int(len(panel) * train_frac)
    la, lb = np.log(panel["a"].iloc[:n_tr]), np.log(panel["b"].iloc[:n_tr])
    _, beta = hedge_ratio(la, lb)
    full = pairs_pnl(panel, beta, strat, cost_bps)
    net_oos = full.net.iloc[n_tr:]
    pos_oos = full.pos.iloc[n_tr:]
    turn = pos_oos.shift(1).fillna(0).diff().abs()
    return PnL(
        equity=(1.0 + net_oos).cumprod(),
        net=net_oos,
        pos=pos_oos,
        n_trades=int((turn > 0).sum()),
    )


def walk_forward(
    panel: pd.DataFrame,
    strat: PairsTradingStrategy,
    cost_bps: float,
    n_folds: int = 5,
    min_train_frac: float = 0.4,
) -> PnL:
    """Expanding-window OOS: re-fit beta on each growing train block, stitch the
    out-of-sample test blocks into one continuous OOS return stream."""
    n = len(panel)
    bounds = np.linspace(int(n * min_train_frac), n, n_folds + 1).astype(int)
    chunks: list[pd.Series] = []
    for k in range(n_folds):
        tr_end, te_end = int(bounds[k]), int(bounds[k + 1])
        if te_end <= tr_end:
            continue
        la, lb = np.log(panel["a"].iloc[:tr_end]), np.log(panel["b"].iloc[:tr_end])
        _, beta = hedge_ratio(la, lb)
        sub = panel.iloc[:te_end]
        pnl = pairs_pnl(sub, beta, strat, cost_bps)
        chunks.append(pnl.net.iloc[tr_end:te_end])
    net = pd.concat(chunks)
    return PnL(equity=(1.0 + net).cumprod(), net=net, pos=pd.Series(dtype=float), n_trades=0)


def _m(pnl: PnL) -> dict[str, float]:
    res = compute_metrics(pnl.equity, periods_per_year=PPY)
    return {
        "sharpe": res.sharpe,
        "sortino": res.sortino,
        "cagr": res.cagr,
        "max_dd": res.max_drawdown,
        "total_ret": res.total_return,
        "n_trades": pnl.n_trades,
    }


def _fmt(d: dict[str, float]) -> str:
    return (
        f"Sharpe {d['sharpe']:+.2f}  Sortino {d['sortino']:+.2f}  "
        f"CAGR {d['cagr']:+.1%}  MaxDD {d['max_dd']:.1%}  "
        f"TotRet {d['total_ret']:+.1%}"
    )


ADF_THRESHOLD = -3.0  # Engle-Granger ~5% level; cointegration is the premise.


def _portfolio(nets: list[pd.Series]) -> PnL:
    port = pd.concat(nets, axis=1).fillna(0.0).mean(axis=1)
    return PnL((1 + port).cumprod(), port, pd.Series(dtype=float), 0)


def run_universe(name: str, pairs: list[tuple[str, str]], loader, cost_bps: float) -> dict:
    print(f"\n{'=' * 78}\n{name}  (cost {cost_bps:g} bps/side)\n{'=' * 78}")
    base = PairsTradingStrategy(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0)

    print(f"\n{'pair':<12}{'beta':>7}{'corr':>7}{'adf_t':>8}{'half_life':>10}  coint?")
    panels: dict[str, pd.DataFrame] = {}
    passing: list[str] = []
    for a, b in pairs:
        key = f"{a}/{b}"
        panel = aligned_closes(loader(a), loader(b))
        panels[key] = panel
        s = screen(panel)
        ok = s["adf_t"] < ADF_THRESHOLD
        if ok:
            passing.append(key)
        print(
            f"{key:<12}{s['beta']:>7.2f}{s['corr']:>7.2f}{s['adf_t']:>8.2f}"
            f"{s['half_life']:>10.1f}  {'YES' if ok else 'no'}"
        )

    print(f"\n{'pair':<12}{'days':>6}  70/30 OOS  /  5-fold WF")
    wf_nets, split_nets = {}, {}
    for key, panel in panels.items():
        oos = split_oos(panel, base, cost_bps)
        wf = walk_forward(panel, base, cost_bps)
        print(f"{key:<12}{len(panel):>6}  {_fmt(_m(oos))}")
        print(f"{'':<18}  WF: {_fmt(_m(wf))}  ({len(wf.net)}d)")
        wf_nets[key] = wf.net
        split_nets[key] = oos.net

    all_split = _portfolio(list(split_nets.values()))
    all_wf = _portfolio(list(wf_nets.values()))
    print("\nPORTFOLIO — all pairs (equal weight)")
    print(f"  70/30 OOS : {_fmt(_m(all_split))}")
    print(f"  5-fold WF : {_fmt(_m(all_wf))}")

    coint_split = _portfolio([split_nets[k] for k in passing]) if passing else None
    coint_wf = _portfolio([wf_nets[k] for k in passing]) if passing else None
    print(f"\nPORTFOLIO — cointegration-filtered (adf_t<{ADF_THRESHOLD}): {passing}")
    if coint_split is not None and coint_wf is not None:
        print(f"  70/30 OOS : {_fmt(_m(coint_split))}")
        print(f"  5-fold WF : {_fmt(_m(coint_wf))}")

    return {
        "panels": panels,
        "wf_nets": wf_nets,
        "split_nets": split_nets,
        "passing": passing,
        "all_wf": all_wf,
        "coint_wf": coint_wf,
        "coint_split": coint_split,
    }


def param_stability(panels: dict[str, pd.DataFrame], passing: list[str], cost_bps: float) -> None:
    """70/30 OOS Sharpe of the cointegration-filtered *portfolio* across a grid
    of neighbouring (lookback, entry_z) — the robustness of the deliverable."""
    print("\nParameter stability — filtered portfolio 70/30 OOS Sharpe:")
    header = "lookback\\entry_z"
    print(f"{header:>16}" + "".join(f"{e:>8.1f}" for e in (1.5, 2.0, 2.5)))
    for lb in (40, 60, 90):
        row = []
        for ez in (1.5, 2.0, 2.5):
            strat = PairsTradingStrategy(lookback=lb, entry_z=ez, exit_z=0.5, stop_z=4.0)
            nets = [split_oos(panels[k], strat, cost_bps).net for k in passing]
            row.append(_m(_portfolio(nets))["sharpe"])
        print(f"{lb:>16}" + "".join(f"{v:>8.2f}" for v in row))


def regime_breakdown(net: pd.Series, regimes: dict[str, tuple[str, str]]) -> None:
    print("\nRegime breakdown (OOS net returns):")
    print(f"{'regime':<18}{'days':>6}{'ann.ret':>10}{'sharpe':>9}{'maxDD':>9}")
    for label, (lo, hi) in regimes.items():
        seg = net[
            (net.index >= pd.Timestamp(lo, tz="UTC")) & (net.index <= pd.Timestamp(hi, tz="UTC"))
        ]
        if len(seg) < 10:
            continue
        eq = (1 + seg).cumprod()
        m = compute_metrics(eq, periods_per_year=PPY)
        ann = (1 + seg.mean()) ** PPY - 1
        print(f"{label:<18}{len(seg):>6}{ann:>10.1%}{m.sharpe:>9.2f}{m.max_drawdown:>9.1%}")


def correlation_vs_longbias(
    pairs_net: pd.Series, panels: dict[str, pd.DataFrame], cost_bps: float
) -> None:
    """Daily-return correlation of the pairs OOS stream against long-biased
    strategies (SMA crossover, BBReversion) and buy-and-hold, run on an
    equal-weight index of the pair legs (a market proxy — the constituents
    dataset has no SPY ETF). A market-neutral book should be ~uncorrelated."""
    from quant.backtest.vbt_engine import VBTEngine
    from quant.strategy.bb_reversion import BBReversion
    from quant.strategy.sma_crossover import SmaCrossover

    legs: dict[str, pd.Series] = {}
    for key, panel in panels.items():
        a, b = key.split("/")
        legs[a] = panel["a"]
        legs[b] = panel["b"]
    idx = pd.DataFrame(legs).dropna()
    index_price = (idx / idx.iloc[0]).mean(axis=1).rename("close")
    bars_idx = index_price.reset_index().assign(
        open=lambda d: d["close"],
        high=lambda d: d["close"],
        low=lambda d: d["close"],
        volume=1.0,
    )
    eng = VBTEngine(init_cash=100_000.0, fees_bps=cost_bps)
    curves = {"pairs_OOS": pairs_net, "buy_hold_index": index_price.pct_change()}
    for label, strat in (
        ("sma_20_50_idx", SmaCrossover(20, 50)),
        ("bb_reversion_idx", BBReversion(bb_window=20, trend_window=100, max_hold=10)),
    ):
        res = eng.run(bars_idx, strat, periods_per_year=PPY)
        curves[label] = res.equity.pct_change()
    df = pd.DataFrame(curves).dropna()
    print("\nCorrelation of daily returns (filtered pairs OOS vs long-biased, EW leg index):")
    print(df.corr().round(3).to_string())


def main() -> None:
    eq = run_universe("US EQUITIES (primary)", EQUITY_PAIRS, get_equity, cost_bps=5.0)
    fx = run_universe("FX MAJORS (cross-check)", FX_PAIRS, get_fx, cost_bps=2.0)

    print(f"\n{'=' * 78}\nROBUSTNESS — cointegration-filtered equity portfolio\n{'=' * 78}")
    param_stability(eq["panels"], eq["passing"], cost_bps=5.0)

    equity_regimes = {
        "2015 selloff": ("2015-01-01", "2016-02-29"),
        "2016 recovery": ("2016-03-01", "2016-12-31"),
        "2017 melt-up": ("2017-01-01", "2017-12-31"),
        "2018 vol spike": ("2018-01-01", "2018-02-28"),
    }
    regime_breakdown(eq["coint_wf"].net, equity_regimes)

    correlation_vs_longbias(eq["coint_wf"].net, eq["panels"], cost_bps=5.0)

    out = pd.DataFrame(
        {
            "equity_coint_oos": eq["coint_wf"].equity,
            "fx_coint_oos": fx["coint_wf"].equity if fx["coint_wf"] else fx["all_wf"].equity,
        }
    )
    out.to_parquet(Path(__file__).resolve().parent / "data" / "pairs_oos_curves.parquet")
    print("\nSaved OOS equity curves -> research/data/pairs_oos_curves.parquet")


if __name__ == "__main__":
    main()
