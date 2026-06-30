"""Citadel-style pod book on REAL committed data — the end-to-end empirical proof.

Runs the whole framework slice on the committed ``market_data/`` US equity baseline (no
network): build three causal sleeves (low-vol / momentum / short-term reversal) from a real
price panel, beta-hedge each against the market (DIA), allocate them into a book (two-tier
risk + dynamic + de-correlated + concentration-capped capital), gate the book, and reconcile
a cost-dragged "live" version against paper. Uses only the package front doors.

    uv run python -m research.citadel_book_e2e
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment import gate_book, reconcile
from quant.portfolio import beta_hedge

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
MARKET = "DIA"  # Dow ETF — the market factor we neutralize against
UNIVERSE = [
    "MSFT",
    "IBM",
    "CSCO",
    "QCOM",
    "TXN",
    "ORCL",
    "ACN",
    "NVDA",
    "AMD",
    "JNJ",
    "LLY",
    "MDT",
    "PG",
    "MCD",
    "SBUX",
    "HD",
    "UPS",
    "GS",
    "BAC",
    "AXP",
    "BLK",
    "SPGI",
    "CVX",
    "COP",
    "SLB",
    "DE",
    "RTX",
]


def _close_panel(symbols: list[str]) -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def _sleeve(weights: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Causal sleeve return: weights formed through t-1 earn return t."""
    w = weights.div(weights.abs().sum(axis=1), axis=0).fillna(0.0)
    return (w.shift(1) * rets).sum(axis=1, min_count=1)


def _low_vol(rets: pd.DataFrame) -> pd.Series:
    inv_vol = 1.0 / rets.rolling(63, min_periods=63).std()
    return _sleeve(inv_vol, rets)


def _momentum(rets: pd.DataFrame) -> pd.Series:
    trailing = (1.0 + rets).rolling(231, min_periods=231).apply(lambda x: x.prod() - 1.0, raw=True)
    score = trailing.shift(21)  # skip the most recent month (12-1 momentum)
    rank = score.rank(axis=1, pct=True)
    weights = (rank >= 0.5).astype(float)  # long the top half
    return _sleeve(weights, rets)


def _reversal(rets: pd.DataFrame) -> pd.Series:
    trailing5 = (1.0 + rets).rolling(5, min_periods=5).apply(lambda x: x.prod() - 1.0, raw=True)
    rank = trailing5.rank(axis=1, pct=True)
    weights = (rank <= 0.5).astype(float)  # long the recent losers
    return _sleeve(weights, rets)


def _gold_trend(gold_close: pd.Series) -> pd.Series:
    """A genuinely cross-asset sleeve: long gold (GLD) only while it trends up (>200d MA).

    Commodity trend has near-zero equity beta, so it is the kind of *uncorrelated* sleeve the
    breadth law actually rewards — unlike three flavors of long-equity idiosyncratic risk."""
    ret = gold_close.pct_change(fill_method=None)
    long_when = (gold_close > gold_close.rolling(200, min_periods=200).mean()).astype(float)
    return long_when.shift(1) * ret  # causal: yesterday's trend state earns today's return


def main() -> None:
    close = _close_panel([*UNIVERSE, MARKET, "GLD"])
    print(
        f"loaded {close.shape[1]} symbols, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})"
    )
    rets = close[UNIVERSE].pct_change(fill_method=None)
    market = close[MARKET].pct_change(fill_method=None)

    raw = {
        "low_vol": _low_vol(rets),
        "momentum": _momentum(rets),
        "reversal": _reversal(rets),
        "gold_trend": _gold_trend(close["GLD"]),  # the uncorrelated cross-asset sleeve
    }
    # factor-neutralize each sleeve against the market (keep the idiosyncratic edge)
    hedged = {k: beta_hedge(v, market, window=252) for k, v in raw.items()}

    for name, r in hedged.items():
        m = compute_metrics((1.0 + r.dropna()).cumprod())
        print(f"  sleeve {name:9s}: hedged Sharpe {m.sharpe:+.2f}, maxDD {m.max_drawdown:+.1%}")

    res = gate_book(hedged, n_trials=3, window=252, family="citadel_real_book")
    print(
        f"\nBOOK verdict: {res.verdict}  (Sharpe {res.sharpe:+.2f}, div_ratio "
        f"{res.detail['div_ratio']:.2f})"
    )
    for g in res.gates:
        print(f"  gate {g.name:16s}: {g.severity.value:4s} — {g.message}")

    # reconcile a live version carrying a 1bp/day cost drag the backtest didn't model
    firm = res.allocation.firm_return.dropna()
    rec = reconcile(firm - 0.0001, firm)
    print(
        f"\nsim-vs-live: tracking_err {rec.tracking_error:.3f}, drift {rec.mean_drift:+.3f}, "
        f"Sharpe decay {rec.sharpe_decay:+.2f}, corr {rec.correlation:.3f}"
    )


if __name__ == "__main__":
    main()
