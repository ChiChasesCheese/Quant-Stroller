"""Low-volatility / betting-against-beta (BAB) — honest validation on committed US equities.

Mechanism: leverage-constrained investors can't lever a low-beta portfolio up to their
target return, so they over-pay for high-beta names; the systematic underpricing of low-beta
/ low-vol stocks is the BAB premium (Frazzini-Pedersen 2014; Black 1972). The tradable form:
long the lowest-trailing-vol stocks, short the highest, market-neutral.

This builds that book *strictly causally* on the committed ``market_data/`` US daily baseline
(no network), then runs it through the framework's anti-self-deception battery and reports an
HONEST PASS/REJECT verdict — a reject is a valid outcome.

    uv run python -m research.lowvol_bab_research
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.turnover import cost_drag, portfolio_turnover
from quant.core.symbols import Symbol
from quant.data.liquidity import amihud_illiquidity
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.stats import honesty_report
from quant.portfolio.factor_risk import (
    factor_risk_decomposition,
    fit_factor_risk_model,
)

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
MARKET = "DIA"  # Dow ETF — the market factor we neutralize / decompose against
VOL_WINDOW = 63  # ~3 trading months trailing realized vol
N_TRIALS = 10  # multiple-testing count for the Harvey-Liu haircut

UNIVERSE = [
    "AAPL", "ABT", "ACN", "ADBE", "AMD", "AMGN", "AXP", "BA", "BAC", "BLK",
    "BMY", "C", "CAT", "CL", "CMCSA", "COP", "COST", "CSCO", "CVX", "DE",
    "DHR", "DIS", "GILD", "GS", "HD", "IBM", "JNJ", "JPM", "KO", "MCD",
    "MRK", "MSFT", "ORCL", "PEP", "PG", "QCOM", "TXN", "UNH", "UPS", "XOM",
]


def _panel(symbols: list[str], field: str) -> pd.DataFrame:
    """Mirror ``citadel_book_e2e._close_panel`` but parameterized by OHLCV field."""
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def _lowvol_weights(rets: pd.DataFrame) -> pd.DataFrame:
    """Causal, market-neutral BAB weights.

    Signal on day t uses only returns through t-1: rank cross-sectionally by trailing 63d
    realized vol, long the lowest-vol tercile, short the highest, demeaned to gross-1
    long/short. Lagged one more day at the return step (``.shift(1)``) so the weight in force
    on day t was knowable at t-1's close — no lookahead.
    """
    vol = rets.rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std()
    # rank is the *signal* date; everything here is already trailing (vol ends at t-1 once shifted)
    rank = vol.rank(axis=1, pct=True)
    n_named = vol.notna().sum(axis=1)
    low = rank <= (1.0 / 3.0)  # lowest-vol tercile -> long
    high = rank >= (2.0 / 3.0)  # highest-vol tercile -> short
    w = pd.DataFrame(0.0, index=rets.index, columns=rets.columns)
    w = w.mask(low, 1.0).mask(high, -1.0)
    # drop rows with too few named members to form both legs
    enough = n_named.ge(6)
    w = w.where(pd.DataFrame({c: enough for c in w.columns}), np.nan)
    # gross-1 long/short (sum |w| == 1 each day); demeaned so net = 0
    gross = w.abs().sum(axis=1).replace(0.0, np.nan)
    w = w.div(gross, axis=0)
    return w.fillna(0.0)


def _strategy_returns(weights: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Weights formed through t-1 (already lagged) earn return t — one more shift for safety."""
    return (weights.shift(1) * rets).sum(axis=1, min_count=1)


def main() -> None:
    close = _panel([*UNIVERSE, MARKET], "close")
    volume = _panel([*UNIVERSE, MARKET], "volume")
    present = [c for c in UNIVERSE if c in close.columns]
    print(
        f"loaded {len(present)} names + {MARKET}, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})"
    )

    rets = close[present].pct_change(fill_method=None)
    market = close[MARKET].pct_change(fill_method=None)

    weights = _lowvol_weights(rets)
    strat = _strategy_returns(weights, rets).dropna()

    # the weight actually in force each day (shifted) — what turnover/decomposition should see
    held = weights.shift(1).dropna(how="all")

    # ---- 1) honesty battery -------------------------------------------------
    rep = honesty_report(strat, n_trials=N_TRIALS, periods_per_year=252)
    print("\n=== honesty_report (BAB low-vol L/S, market-neutral) ===")
    print(f"  observations      : {rep.n_obs}  ({rep.observed_years:.1f} yrs)")
    print(f"  naive Sharpe      : {rep.naive_sharpe:+.3f}")
    print(f"  Lo Sharpe (serial): {rep.lo_sharpe:+.3f}")
    print(f"  PSR  P(SR>0)      : {rep.psr:.3f}")
    print(f"  MinTRL required   : {rep.required_years:.1f} yrs vs {rep.observed_years:.1f} observed")
    print(f"  Harvey-Liu haircut: {rep.haircut_ratio:.1%} removed "
          f"-> surviving Sharpe {rep.surviving_sharpe:+.3f} (n_trials={N_TRIALS})")
    print(f"  significant       : {rep.significant}")

    # ---- 2) factor-risk decomposition on the last-date book -----------------
    last_w = held.iloc[-1]
    model = fit_factor_risk_model(rets, market.to_frame(MARKET))
    decomp = factor_risk_decomposition(last_w, model)
    idio_frac = 1.0 - decomp.factor_fraction
    print("\n=== factor risk decomposition (last-date book, factor = DIA) ===")
    print(f"  market-factor beta exposure : {(model.loadings[MARKET] * last_w).sum():+.4f}")
    print(f"  systematic (market) fraction: {decomp.factor_fraction:.1%}")
    print(f"  idiosyncratic fraction      : {idio_frac:.1%}")

    # ---- 3) transaction-cost robustness -------------------------------------
    turn = portfolio_turnover(held)
    ann_ret = strat.mean() * 252
    print("\n=== transaction-cost robustness ===")
    print(f"  one-sided daily turnover : {turn:.3f}  (gross annual return {ann_ret:+.2%})")
    survives = True
    for bps in (5.0, 10.0):
        drag = cost_drag(held, cost_bps=bps)
        net = ann_ret - drag
        sd = strat.std(ddof=1) * np.sqrt(252)
        net_sharpe = net / sd if sd > 0 else float("nan")
        ok = net_sharpe > 0.0
        survives = survives and ok
        print(f"  @ {bps:>4.0f} bps: drag {drag:.2%}/yr -> net {net:+.2%}/yr, "
              f"net Sharpe {net_sharpe:+.3f}  ({'survives' if ok else 'DIES'})")

    # ---- 4) liquidity context ----------------------------------------------
    illiq = amihud_illiquidity(close[present], volume[present]).sort_values(ascending=False)
    print("\n=== Amihud illiquidity (impact per $1M; higher = less liquid) ===")
    print(f"  median {illiq.median():.4e} | most illiquid: "
          f"{', '.join(f'{k} {v:.2e}' for k, v in illiq.head(3).items())}")
    print(f"  most liquid: {', '.join(f'{k} {v:.2e}' for k, v in illiq.tail(3).items())}")

    # ---- verdict ------------------------------------------------------------
    psr_ok = rep.psr >= 0.95
    trl_ok = rep.observed_years >= rep.required_years
    haircut_ok = rep.surviving_sharpe > 0.0
    passed = bool(psr_ok and trl_ok and haircut_ok and survives and rep.significant)
    print("\n=== VERDICT ===")
    print(f"  PSR>=0.95          : {psr_ok}")
    print(f"  observed>=MinTRL   : {trl_ok}")
    print(f"  survives haircut   : {haircut_ok}")
    print(f"  survives 2x cost   : {survives}")
    print(f"  >>> {'PASS' if passed else 'REJECT'} <<<")


if __name__ == "__main__":
    main()
