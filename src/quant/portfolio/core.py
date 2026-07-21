"""Portfolio-owned pure transforms shared with the backtest stack.

``trades_from_weights`` used to live in ``quant.backtest.trades``, but portfolio
construction (Edge sizing) needs the same pure weight→trade transform and
``quant.backtest.regime`` already imports ``quant.portfolio.risk_metrics`` —
importing the other way (``portfolio.construction -> backtest.trades``) closed a
``portfolio ↔ backtest`` cycle. The transform touches no backtest state (no
engine, no cost model), so it belongs on the foundation side: here, in
``quant.portfolio.core``. ``quant.backtest.trades`` re-exports it for existing
callers (qs-2ql).
"""

from __future__ import annotations

import pandas as pd


def trades_from_weights(weights: pd.DataFrame, returns: pd.DataFrame) -> pd.DataFrame:
    """Split a weight panel into one row per trade.

    A trade is a maximal run of consecutive dates where a ticker's weight is
    non-zero and SAME-signed. Alignment convention (pinned in tests): ``weights``
    is the position *held* on day ``t`` (already shifted to be causal), and
    ``returns`` is that same day's return of the position, so the realized
    contribution on day ``t`` is ``weight_t * return_t``. ``pnl`` is the sum of
    those contributions over the segment. No lookahead.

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


def _sign(x: float) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0
