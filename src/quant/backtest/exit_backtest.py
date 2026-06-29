"""Backtest an exit-managed strategy (entries + ExitPolicy) and a thin multi-symbol
per-symbol runner — the freqtrade execution model.

``backtest_with_exits`` simulates trades via :func:`quant.strategy.exits.simulate_exits`
(so stop/ROI/trailing fills are honored exactly), nets a round-trip cost, and reports
a trade-compounded equity plus freqtrade-flavored stats (win rate, profit factor,
drawdown). ``run_universe`` runs the *same* strategy independently per symbol — each
its own trade lifecycle — and aggregates equal-capital, mirroring how freqtrade trades
a whole pairlist."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quant.strategy.exits import ExitPolicy, simulate_exits


@dataclass
class ExitBacktest:
    trades: pd.DataFrame
    equity: pd.Series
    stats: dict[str, float]


def _equity_from_net(net: pd.Series, start_ts: pd.Timestamp) -> pd.Series:
    """Trade-compounded equity indexed by exit_ts, with a leading 1.0 at ``start_ts``
    (the first trade's entry, which precedes every exit so the index stays unique)."""
    if net.empty:
        return pd.Series([1.0])
    eq = (1.0 + net).cumprod()
    return pd.concat([pd.Series([1.0], index=[start_ts]), eq])


def _stats(net: pd.Series, equity: pd.Series) -> dict[str, float]:
    if net.empty:
        return {
            "n_trades": 0,
            "win_rate": 0.0,
            "total_return": 0.0,
            "avg_ret": 0.0,
            "profit_factor": 0.0,
            "max_drawdown": 0.0,
        }
    wins = net[net > 0].sum()
    losses = -net[net < 0].sum()
    return {
        "n_trades": len(net),
        "win_rate": float((net > 0).mean()),
        "total_return": float(equity.iloc[-1] - 1.0),
        "avg_ret": float(net.mean()),
        "profit_factor": float(wins / losses) if losses > 0 else float("inf"),
        "max_drawdown": float((equity / equity.cummax() - 1.0).min()),
    }


def backtest_with_exits(
    entries: pd.Series,
    exits: pd.Series,
    bars: pd.DataFrame,
    policy: ExitPolicy,
    *,
    cost_bps: float = 10.0,
    bar_minutes: int | None = None,
) -> ExitBacktest:
    """Backtest one symbol's entries + ExitPolicy; ``cost_bps`` is charged per leg."""
    trades = simulate_exits(entries, exits, bars, policy, bar_minutes=bar_minutes)
    if trades.empty:
        return ExitBacktest(
            trades, pd.Series([1.0]), _stats(pd.Series(dtype=float), pd.Series([1.0]))
        )
    net = (trades["ret"] - 2.0 * cost_bps / 1e4).astype(float)
    net.index = pd.DatetimeIndex(trades["exit_ts"])
    equity = _equity_from_net(net, pd.Timestamp(trades["entry_ts"].iloc[0]))
    return ExitBacktest(trades, equity, _stats(net, equity))


def run_universe(
    panels: dict[str, dict[str, pd.Series | pd.DataFrame]],
    policy: ExitPolicy,
    *,
    cost_bps: float = 10.0,
    bar_minutes: int | None = None,
) -> ExitBacktest:
    """Run the same ExitPolicy independently across symbols, aggregate equal-capital.

    ``panels[symbol] = {"entries":..., "exits":..., "bars":...}``. Each symbol gets a
    full per-symbol trade lifecycle; the portfolio equity is the equal-weight mean of
    the per-symbol equity curves on a shared timeline."""
    all_trades: list[pd.DataFrame] = []
    curves: list[pd.Series] = []
    for sym, p in panels.items():
        bt = backtest_with_exits(
            p["entries"],
            p["exits"],
            p["bars"],
            policy,
            cost_bps=cost_bps,
            bar_minutes=bar_minutes,
        )
        if not bt.trades.empty:
            all_trades.append(bt.trades.assign(symbol=sym))
            curves.append(bt.equity[bt.equity.index.notna()])

    if not curves:
        empty = pd.DataFrame()
        return ExitBacktest(
            empty, pd.Series([1.0]), _stats(pd.Series(dtype=float), pd.Series([1.0]))
        )

    timeline = curves[0].index
    for c in curves[1:]:
        timeline = timeline.union(c.index)
    aligned = [c.reindex(timeline).ffill().fillna(1.0) for c in curves]
    portfolio = pd.concat(aligned, axis=1).mean(axis=1)

    trades = pd.concat(all_trades, ignore_index=True)
    stats = {
        "n_trades": len(trades),
        "win_rate": float((trades["ret"] > 0).mean()),
        "total_return": float(portfolio.iloc[-1] - 1.0),
        "avg_ret": float(trades["ret"].mean()),
        "profit_factor": float(
            trades.loc[trades["ret"] > 0, "ret"].sum()
            / max(1e-12, -trades.loc[trades["ret"] < 0, "ret"].sum())
        ),
        "max_drawdown": float((portfolio / portfolio.cummax() - 1.0).min()),
    }
    return ExitBacktest(trades, portfolio, stats)
