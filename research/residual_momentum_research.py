"""Does RESIDUAL (idiosyncratic) momentum beat ordinary 12-1 momentum — honestly?

Residual momentum (Blitz, Huij & Martens 2011) measures the trailing 12-1 return on
*market-beta-neutralized* (residual) returns rather than total returns. Mechanism:
stripping out the part of each stock's return explained by its trailing market beta
removes the time-varying market bet baked into ordinary momentum, leaving a cleaner
stock-selection signal — so it should be (a) more idiosyncratic and (b) cleaner-Sharpe.

This runs the whole test on the committed ``market_data/`` US-equity baseline (no
network), 2008-01 -> 2022-12, market proxy DIA. Both books are built identically; the
only difference is whether the momentum signal is computed on RESIDUAL or TOTAL returns.
Validation is the public honesty battery (Lo Sharpe / PSR / MinTRL / Harvey-Liu haircut)
plus a factor-risk decomposition of each book's last-date weights against DIA.

    uv run python -m research.residual_momentum_research
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.stats import HonestyReport, honesty_report
from quant.portfolio.factor_risk import (
    beta_hedge,
    factor_risk_decomposition,
    fit_factor_risk_model,
)

START = pd.Timestamp("2008-01-01", tz="UTC")
END = pd.Timestamp("2022-12-31", tz="UTC")
MARKET = "DIA"  # Dow ETF — the market factor we neutralize against
LOOKBACK = 231  # ~11 months of cumulative momentum
SKIP = 21  # skip the most recent month (12-1 momentum)
BETA_WINDOW = 252  # trailing window for the causal beta hedge
N_TRIALS = 10  # multiple-testing count for the haircut / honesty report

UNIVERSE = [
    "MSFT", "IBM", "CSCO", "QCOM", "TXN", "ORCL", "ACN", "NVDA", "AMD",
    "JNJ", "LLY", "MDT", "PG", "MCD", "SBUX", "HD", "UPS",
    "GS", "BAC", "AXP", "BLK", "SPGI", "CVX", "COP", "SLB", "DE", "RTX",
]


def _close_panel(symbols: list[str]) -> pd.DataFrame:
    store = CsvBarStore()
    cols: dict[str, pd.Series] = {}
    for s in symbols:
        df = store.read_bars(Symbol.parse(f"us.stock.{s}"), "1d", START, END)
        if not df.empty:
            cols[s] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().dropna(how="all")


def _momentum_signal(ret_streams: pd.DataFrame) -> pd.DataFrame:
    """12-1 cumulative return of each column's return stream (causal, NaN-safe).

    Trailing ``LOOKBACK``-day compounded return, then ``.shift(SKIP)`` to drop the most
    recent month. Works identically on total returns (ordinary momentum) or residual
    returns (residual momentum) — the stream is the only thing that differs."""
    trailing = (1.0 + ret_streams).rolling(LOOKBACK, min_periods=LOOKBACK).apply(
        lambda x: x.prod() - 1.0, raw=True
    )
    return trailing.shift(SKIP)


def _book_weights(signal: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional demeaned, gross-1 long/short weights from a signal panel.

    Demean each row, scale to gross exposure 1 (|w| sums to 1). High-signal names go long,
    low-signal short — a dollar-neutral momentum book. NOT yet lagged (caller lags by 1)."""
    demeaned = signal.sub(signal.mean(axis=1), axis=0)
    gross = demeaned.abs().sum(axis=1)
    return demeaned.div(gross.where(gross > 0.0), axis=0).fillna(0.0)


def _book_returns(weights: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Weights formed through t-1 (``.shift(1)``) earn the *total* return t. The book is
    always realized on total returns — the residual stream only drives signal formation."""
    return (weights.shift(1) * rets).sum(axis=1, min_count=1)


def _report_line(name: str, hr: HonestyReport) -> str:
    return (
        f"  {name:22s}: naive {hr.naive_sharpe:+.2f}  Lo {hr.lo_sharpe:+.2f}  "
        f"PSR {hr.psr:.3f}  MinTRL {hr.required_years:6.1f}y vs obs {hr.observed_years:.1f}y  "
        f"haircut {hr.haircut_ratio:.2f}  survives {hr.surviving_sharpe:+.2f}  "
        f"sig={hr.significant}"
    )


def main() -> None:
    close = _close_panel([*UNIVERSE, MARKET])
    print(
        f"loaded {close.shape[1]} symbols, {close.shape[0]} days "
        f"({close.index[0].date()} -> {close.index[-1].date()})\n"
    )
    rets = close[UNIVERSE].pct_change(fill_method=None)
    market = close[MARKET].pct_change(fill_method=None)

    # RESIDUAL return streams: each name minus its causal (lagged-beta) market component.
    residual = pd.DataFrame(
        {c: beta_hedge(rets[c], market, window=BETA_WINDOW) for c in UNIVERSE}
    )

    # Two books, identical construction; only the signal stream differs.
    w_total = _book_weights(_momentum_signal(rets))
    w_resid = _book_weights(_momentum_signal(residual))
    r_total = _book_returns(w_total, rets).dropna()
    r_resid = _book_returns(w_resid, rets).dropna()

    # ---- honest validation of BOTH books ----
    print("HONESTY BATTERY (n_trials=10):")
    hr_resid = honesty_report(r_resid, n_trials=N_TRIALS)
    hr_total = honesty_report(r_total, n_trials=N_TRIALS)
    print(_report_line("residual momentum", hr_resid))
    print(_report_line("ordinary momentum", hr_total))

    m_resid = compute_metrics((1.0 + r_resid).cumprod())
    m_total = compute_metrics((1.0 + r_total).cumprod())
    print(
        f"\n  equity Sharpe: residual {m_resid.sharpe:+.2f} (maxDD {m_resid.max_drawdown:+.1%})"
        f"  |  ordinary {m_total.sharpe:+.2f} (maxDD {m_total.max_drawdown:+.1%})"
    )

    # ---- factor-risk decomposition of each book's LAST-DATE weights (DIA as factor) ----
    model = fit_factor_risk_model(rets, market.to_frame(MARKET))
    last_resid = w_resid.iloc[-1]
    last_total = w_total.iloc[-1]
    d_resid = factor_risk_decomposition(last_resid, model)
    d_total = factor_risk_decomposition(last_total, model)
    idio_resid = 1.0 - d_resid.factor_fraction
    idio_total = 1.0 - d_total.factor_fraction
    print("\nLAST-DATE FACTOR RISK (DIA factor):")
    print(
        f"  residual momentum: systematic {d_resid.factor_fraction:.3f}  "
        f"idiosyncratic {idio_resid:.3f}"
    )
    print(
        f"  ordinary momentum: systematic {d_total.factor_fraction:.3f}  "
        f"idiosyncratic {idio_total:.3f}"
    )

    # ---- VERDICT ----
    cleaner = idio_resid > idio_total  # residual book is more idiosyncratic (mechanism check)
    beats = m_resid.sharpe > m_total.sharpe  # residual beats ordinary on Sharpe
    survives = hr_resid.significant  # residual survives the honest battery
    print("\nVERDICT:")
    print(f"  residual MORE idiosyncratic than ordinary? {cleaner}")
    print(f"  residual BEATS ordinary on Sharpe?         {beats}")
    print(f"  residual SURVIVES honest validation?       {survives}")
    if survives and beats:
        verdict = "PASS — residual momentum is real AND beats ordinary"
    elif survives and not beats:
        verdict = "PARTIAL — residual survives but does NOT beat ordinary"
    else:
        verdict = "REJECT — residual momentum does not survive honest validation"
    print(f"  => {verdict}")


if __name__ == "__main__":
    main()
