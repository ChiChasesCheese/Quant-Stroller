"""Derive a per-trade list from a weight panel.

A *trade* is a maximal run of consecutive dates on which a ticker's held weight
is non-zero and same-signed. Alignment convention (pinned in tests):
``weights`` is the position *held* on day ``t`` (already shifted to be causal),
and ``returns`` is that same day's return of the position, so the realized
contribution on day ``t`` is ``weight_t * return_t``. The trade's ``pnl`` is the
sum of those contributions over the segment. No lookahead.
"""

from __future__ import annotations

import pandas as pd


def trades_from_weights(weights: pd.DataFrame, returns: pd.DataFrame) -> pd.DataFrame:
    """Split a weight panel into one row per trade.

    A trade is a maximal run of consecutive dates where a ticker's weight is
    non-zero and SAME-signed. ``pnl`` is ``sum_t weight_t * return_t`` over the
    segment.

    Columns: ``ticker, entry_date, exit_date, direction (+1/-1), pnl, bars``.
    """
    rows: list[dict[str, object]] = []
    rets = returns.reindex(index=weights.index, columns=weights.columns)
    for ticker in weights.columns:
        w = weights[ticker]
        r = rets[ticker]
        sign = w.apply(_sign)
        start: int | None = None
        for i in range(len(w)):
            s = sign.iat[i]
            if s != 0 and start is None:
                start = i  # open a segment
            # close when sign goes flat or flips, or at the last bar
            ends = start is not None and (s == 0 or s != sign.iat[start] or i == len(w) - 1)
            if ends:
                assert start is not None
                end = i if (s != 0 and s == sign.iat[start]) else i - 1
                seg = slice(start, end + 1)
                pnl = float((w.iloc[seg] * r.iloc[seg]).sum())
                rows.append(
                    {
                        "ticker": ticker,
                        "entry_date": w.index[start],
                        "exit_date": w.index[end],
                        "direction": int(sign.iat[start]),
                        "pnl": pnl,
                        "bars": end - start + 1,
                    }
                )
                start = None
                # the current bar may itself open a new (opposite-signed) segment
                if s != 0:
                    start = i
    return pd.DataFrame(
        rows, columns=["ticker", "entry_date", "exit_date", "direction", "pnl", "bars"]
    )


def trade_stats(trades: pd.DataFrame) -> dict[str, float]:
    """Freqtrade-style trade-quality stats — a pure group-by over the trade list.

    Returns ``n_trades, win_rate, profit_factor, expectancy, avg_bars, best,
    worst``. Edge cases: no trades => every value 0.0 (``profit_factor`` 0.0, not
    inf); trades but no losing trade => ``profit_factor`` is ``+inf`` (gross win
    over zero gross loss is undefined; +inf is the sentinel).
    """
    n = len(trades)
    if n == 0:
        return {
            "n_trades": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "avg_bars": 0.0,
            "best": 0.0,
            "worst": 0.0,
        }
    pnl = trades["pnl"].astype(float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_win = float(wins.sum())
    gross_loss = float(-losses.sum())
    # no losing trade => gross_win / 0 is undefined; +inf is the sentinel
    profit_factor = gross_win / gross_loss if gross_loss > 0 else float("inf")
    return {
        "n_trades": float(n),
        "win_rate": float(len(wins) / n),
        "profit_factor": profit_factor,
        "expectancy": float(pnl.mean()),
        "avg_bars": float(trades["bars"].astype(float).mean()),
        "best": float(pnl.max()),
        "worst": float(pnl.min()),
    }


def _sign(x: float) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0
