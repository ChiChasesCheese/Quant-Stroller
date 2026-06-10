"""End-to-end validation harness for the TurnOfMonth strategy.

Runs the full acceptance checklist from the agent brief:

  1. **Traditional-market anchor**: SPY, AAPL, AMZN, NVDA (US equities).
  2. **Forex cross-check**: EUR/USD (limited to 2012-2022 by available data).
  3. **Crypto robustness**: BTC, ETH (coinmetrics — included only to test
     the prior that TOM is an equity-flow phenomenon and should be weak
     on assets without 401(k)-style payroll flows).
  4. **OOS via expanding walk-forward**, 5 folds, 70/30 train/test split.
  5. **Parameter stability** over the (entry, hold) grid {0,1,2} x {2,3,4}.
  6. **Regime breakdown**: 2020-21, 2022, 2023-25.
  7. **Correlation matrix** against bb_reversion, sma_crossover,
     trend_following on the same SPY bars.

Outputs are tab-printed for direct paste into ``research/turn_of_month.md``.
This script is *not* a unit test — it makes network calls (via the
project-local equity_loader / data_loader cache) and is intentionally
slow. The unit-test contract is in ``tests/test_turn_of_month.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Make repo root importable so we can hit research/ siblings + src/quant.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

from data_loader import fetch_coin  # noqa: E402
from data_loader import slice_window as slice_coin  # noqa: E402
from equity_loader import fetch_equity, fetch_fx_daily, fetch_spy, slice_window  # noqa: E402

from quant.backtest.vbt_engine import VBTEngine  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402
from quant.strategy.turn_of_month import TurnOfMonth  # noqa: E402

PRIMARY_TRADITIONAL = {
    "SPY": (fetch_spy, ()),
    "AAPL": (fetch_equity, ("AAPL",)),
    "AMZN": (fetch_equity, ("AMZN",)),
    "NVDA": (fetch_equity, ("NVDA",)),
}
FX_CROSSCHECK = {
    "EURUSD": (fetch_fx_daily, ("EURUSD",)),
}
CRYPTO_ROBUSTNESS = {
    "BTC": ("btc",),
    "ETH": ("eth",),
}

# Fee schedule per the brief.
FEES_BPS = {
    "us": 5.0,
    "fx": 2.0,
    "crypto": 10.0,
}

# Regime boundaries — chosen ex-ante from the brief, not curve-fit.
REGIMES = {
    "covid_bull_2020_21": ("2020-01-01", "2021-12-31"),
    "bear_2022": ("2022-01-01", "2022-12-31"),
    "recovery_2023_25": ("2023-01-01", "2025-12-31"),
}


def _load_bars(label: str) -> pd.DataFrame:
    """Look up the loader for ``label`` and return its bars."""
    if label in PRIMARY_TRADITIONAL:
        fn, args = PRIMARY_TRADITIONAL[label]
        return fn(*args)
    if label in FX_CROSSCHECK:
        fn, args = FX_CROSSCHECK[label]
        return fn(*args)
    if label in CRYPTO_ROBUSTNESS:
        (sym,) = CRYPTO_ROBUSTNESS[label]
        return fetch_coin(sym)
    raise KeyError(label)


def _fee_for(label: str) -> float:
    if label in PRIMARY_TRADITIONAL:
        return FEES_BPS["us"]
    if label in FX_CROSSCHECK:
        return FEES_BPS["fx"]
    return FEES_BPS["crypto"]


def _run_one(bars: pd.DataFrame, strat: TurnOfMonth, fees_bps: float) -> dict[str, float]:
    res = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(bars, strat)
    s = res.summary()
    return {
        "sharpe": s["sharpe"],
        "sortino": s["sortino"],
        "max_dd": s["max_drawdown"],
        "cagr": s["cagr"],
        "calmar": s["calmar"],
        "total_return": s["total_return"],
    }


# ----------------------------- walk-forward -----------------------------


def walk_forward_eval(
    bars: pd.DataFrame,
    strat_factory: callable,
    n_folds: int = 5,
    fees_bps: float = 5.0,
) -> pd.DataFrame:
    """Expanding-window walk-forward. Yields the strategy returns on each
    OOS fold and a concatenated OOS Sharpe / DD. TurnOfMonth has no fitted
    parameters, so 'train' is a no-op — the OOS Sharpe is purely the
    held-out-window Sharpe with no in-sample tuning available to it.

    Splits the bars into ``n_folds`` consecutive OOS windows after a
    burn-in of the first 30% of the series; train segments are the
    cumulative bars up to each OOS window. We log per-fold metrics.
    """
    n = len(bars)
    burn = int(0.3 * n)
    rest = n - burn
    fold_size = rest // n_folds
    rows = []
    for k in range(n_folds):
        start = burn + k * fold_size
        end = burn + (k + 1) * fold_size if k < n_folds - 1 else n
        oos = bars.iloc[start:end].reset_index(drop=True)
        if len(oos) < 25:  # too short to evaluate
            continue
        m = _run_one(oos, strat_factory(), fees_bps)
        rows.append(
            {
                "fold": k,
                "start": str(oos["ts"].iloc[0].date()),
                "end": str(oos["ts"].iloc[-1].date()),
                "n_bars": len(oos),
                **m,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------- regime breakdown ----------------------------


def regime_breakdown(bars: pd.DataFrame, strat: TurnOfMonth, fees_bps: float) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        sub = slice_window(bars, s, e)
        if len(sub) < 25:
            continue
        m = _run_one(sub, strat, fees_bps)
        rows.append(
            {
                "regime": name,
                "n_bars": len(sub),
                "start": str(sub["ts"].iloc[0].date()),
                "end": str(sub["ts"].iloc[-1].date()),
                **m,
            }
        )
    return pd.DataFrame(rows)


# ---------------------- correlation vs existing strats --------------------


def equity_curve_returns(bars: pd.DataFrame, strat, fees_bps: float) -> pd.Series:
    """Just the per-bar returns of running ``strat`` on ``bars``."""
    res = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(bars, strat)
    return res.equity.pct_change().dropna()


def correlation_matrix_spy(bars: pd.DataFrame, fees_bps: float) -> pd.DataFrame:
    """Correlation matrix of *daily strategy returns* on SPY for the
    single-asset strategies in the repo: TurnOfMonth (candidate),
    BBReversion, SmaCrossover. Includes buy-and-hold SPY returns as the
    market baseline. Portfolio strategies (trend_following, *momentum*)
    are multi-asset and excluded; correlation of any *single-asset*
    strategy with the market is the relevant test for "is the strategy
    just a beta trade".
    """
    spy_returns = bars.set_index("ts")["close"].astype(float).pct_change().dropna()
    curves = {
        "tom_1_3": equity_curve_returns(bars, TurnOfMonth(1, 3), fees_bps),
        "bb_reversion": equity_curve_returns(
            bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps
        ),
        "sma_20_50": equity_curve_returns(bars, SmaCrossover(fast=20, slow=50), fees_bps),
        "buy_hold_spy": spy_returns,
    }
    df = pd.DataFrame(curves).dropna(how="all")
    return df.corr()


# ---------------------------- main pipeline ----------------------------


def primary_table(start: str = "2005-01-01") -> pd.DataFrame:
    """Per-asset summary stats over the longest aligned window."""
    rows = []
    for label in list(PRIMARY_TRADITIONAL) + list(FX_CROSSCHECK):
        bars = _load_bars(label)
        bars = slice_window(bars, start)
        if len(bars) < 252:
            continue
        m = _run_one(bars, TurnOfMonth(1, 3), _fee_for(label))
        m_bh = _run_one_buy_hold(bars)
        rows.append(
            {
                "asset": label,
                "n_bars": len(bars),
                "start": str(bars["ts"].iloc[0].date()),
                "end": str(bars["ts"].iloc[-1].date()),
                "in_market_frac": _in_market_fraction(bars),
                "strat_sharpe": m["sharpe"],
                "strat_cagr": m["cagr"],
                "strat_max_dd": m["max_dd"],
                "strat_calmar": m["calmar"],
                "bh_sharpe": m_bh["sharpe"],
                "bh_cagr": m_bh["cagr"],
                "bh_max_dd": m_bh["max_dd"],
            }
        )
    return pd.DataFrame(rows)


def crypto_appendix_table(start: str = "2018-01-01") -> pd.DataFrame:
    rows = []
    for label in CRYPTO_ROBUSTNESS:
        bars = _load_bars(label)
        bars = slice_coin(bars, start)
        if len(bars) < 252:
            continue
        m = _run_one(bars, TurnOfMonth(1, 3), FEES_BPS["crypto"])
        m_bh = _run_one_buy_hold(bars)
        rows.append(
            {
                "asset": label,
                "n_bars": len(bars),
                "strat_sharpe": m["sharpe"],
                "strat_cagr": m["cagr"],
                "strat_max_dd": m["max_dd"],
                "bh_sharpe": m_bh["sharpe"],
                "bh_cagr": m_bh["cagr"],
                "bh_max_dd": m_bh["max_dd"],
            }
        )
    return pd.DataFrame(rows)


def _in_market_fraction(bars: pd.DataFrame) -> float:
    strat = TurnOfMonth(1, 3)
    sig = strat.signals(bars)
    state = pd.Series(0, index=range(len(bars)), dtype=int)
    state[sig.long_entries.values] = 1
    state[sig.long_exits.values] = -1
    raw = state.replace(0, np.nan).ffill().fillna(0)
    return float((raw > 0).mean())


class _BuyHold(TurnOfMonth):
    """Just for the buy-and-hold benchmark in the per-asset table."""

    def __init__(self) -> None:
        super().__init__(1, 3)
        self.name = "buy_hold"

    def signals(self, bars):  # type: ignore[override]
        from quant.strategy.base import Signal

        n = len(bars)
        entries = pd.Series([True] + [False] * (n - 1), dtype=bool)
        exits = pd.Series([False] * n, dtype=bool)
        return Signal(long_entries=entries, long_exits=exits)


def _run_one_buy_hold(bars: pd.DataFrame) -> dict[str, float]:
    return _run_one(bars, _BuyHold(), 0.0)


# ------------------------ parameter stability grid ------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float) -> pd.DataFrame:
    rows = []
    for entry in (0, 1, 2):
        for hold in (2, 3, 4):
            m = _run_one(bars, TurnOfMonth(entry, hold), fees_bps)
            rows.append(
                {
                    "entry": entry,
                    "hold": hold,
                    "sharpe": m["sharpe"],
                    "cagr": m["cagr"],
                    "max_dd": m["max_dd"],
                }
            )
    return pd.DataFrame(rows)


# ---------------------------- driver ----------------------------


def main() -> None:
    pd.set_option("display.precision", 4)
    pd.set_option("display.width", 200)

    print("=" * 78)
    print("PRIMARY TABLE — traditional markets, full 2005→2026 window")
    print("=" * 78)
    tbl = primary_table(start="2005-01-01")
    print(tbl.to_string(index=False))

    print("\n" + "=" * 78)
    print("PARAMETER GRID — SPY, full window")
    print("=" * 78)
    spy = slice_window(fetch_spy(), "2005-01-01")
    print(param_grid_sharpe(spy, FEES_BPS["us"]).to_string(index=False))

    print("\n" + "=" * 78)
    print("WALK-FORWARD (5-fold expanding-OOS) — SPY")
    print("=" * 78)
    wf = walk_forward_eval(spy, lambda: TurnOfMonth(1, 3), n_folds=5, fees_bps=FEES_BPS["us"])
    print(wf.to_string(index=False))
    if not wf.empty:
        # OOS Sharpe = sharpe of concatenated equity across OOS folds.
        oos_concat = pd.concat(
            [
                VBTEngine(init_cash=100_000.0, fees_bps=FEES_BPS["us"])
                .run(
                    spy.iloc[
                        int(0.3 * len(spy)) + k * ((len(spy) - int(0.3 * len(spy))) // 5) : int(
                            0.3 * len(spy)
                        )
                        + (k + 1) * ((len(spy) - int(0.3 * len(spy))) // 5)
                        if k < 4
                        else len(spy)
                    ].reset_index(drop=True),
                    TurnOfMonth(1, 3),
                )
                .equity.pct_change()
                .dropna()
                for k in range(5)
            ]
        )
        sharpe_oos = float(oos_concat.mean() / oos_concat.std() * np.sqrt(252))
        print(f"\nConcatenated OOS Sharpe (SPY): {sharpe_oos:.3f}")

    for label in ("SPY", "AAPL", "AMZN", "NVDA"):
        bars = slice_window(_load_bars(label), "2010-01-01")
        if len(bars) < 252:
            continue
        print("\n" + "=" * 78)
        print(f"REGIME BREAKDOWN — {label}, default (1,3)")
        print("=" * 78)
        rb = regime_breakdown(bars, TurnOfMonth(1, 3), _fee_for(label))
        print(rb.to_string(index=False))

    print("\n" + "=" * 78)
    print("CORRELATION MATRIX — TOM vs other strategies, on SPY 2005→2026")
    print("=" * 78)
    print(correlation_matrix_spy(spy, FEES_BPS["us"]).to_string())

    print("\n" + "=" * 78)
    print("CRYPTO ROBUSTNESS APPENDIX — BTC, ETH 2018→")
    print("=" * 78)
    print(crypto_appendix_table().to_string(index=False))


if __name__ == "__main__":
    main()
