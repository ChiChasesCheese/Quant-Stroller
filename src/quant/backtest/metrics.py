"""Common risk-adjusted metrics computed from an equity curve."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from quant.core.cadence import Cadence, CadencePlan

DEFAULT_PERIODS_PER_YEAR = 252
"""Legacy default: US daily sessions. Kept so every pre-cadence caller is byte-identical.

Prefer ``cadence=``/``market=`` (qs-lve.12) — that derives the factor from the market's
real calendar (crypto daily is 365, a US minute book is 97_740, tick has none at all)
instead of assuming a US equity day.
"""


@dataclass
class BacktestResult:
    equity: pd.Series  # cumulative equity curve
    returns: pd.Series  # per-bar returns
    trades: pd.DataFrame | None = None
    total_return: float = 0.0
    cagr: float = 0.0
    sharpe: float = 0.0
    sortino: float = 0.0
    max_drawdown: float = 0.0
    calmar: float = 0.0
    max_drawdown_duration: int = 0
    best_day: float = 0.0
    worst_day: float = 0.0
    avg_daily_return: float = 0.0
    win_day_pct: float = 0.0

    def summary(self) -> dict[str, float]:
        return {
            k: v
            for k, v in asdict(self).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }


def compute_metrics(
    equity: pd.Series,
    periods_per_year: int | None = None,
    risk_free: float = 0.0,
    *,
    cadence: str | Cadence | None = None,
    market: str | None = None,
) -> BacktestResult:
    """Performance metrics from an equity curve.

    `risk_free` is an ANNUAL risk-free rate. It is subtracted (per period) from returns
    only for the risk-adjusted ratios (Sharpe, Sortino) — those measure *excess* return.
    Default 0.0 is correct for a self-financing market-neutral long/short book (it ties up
    no net cash, so its return is already excess); pass e.g. 0.04 for a net-long strategy
    whose capital could otherwise earn the risk-free rate. Absolute metrics (CAGR, total
    return, drawdown) are unaffected.

    Annualization (qs-lve.12): pass ``market=`` (and optionally ``cadence=`` to override
    the market's declared tier) to DERIVE ``periods_per_year`` from the real trading
    calendar — a crypto daily book is 365, a US minute book 97_740, a tick book has no
    honest factor and raises. Passing ``periods_per_year`` explicitly still works and is
    unchanged; passing both is ambiguous and rejected. Passing neither keeps the legacy
    :data:`DEFAULT_PERIODS_PER_YEAR` (252)."""
    periods_per_year = _resolve_periods_per_year(periods_per_year, cadence, market)
    equity = equity.dropna()
    if equity.empty:
        return BacktestResult(equity=equity, returns=pd.Series(dtype=float))

    returns = equity.pct_change().dropna()
    total_return = float(equity.iloc[-1] / equity.iloc[0] - 1.0)
    years = max(len(equity) / periods_per_year, 1e-9)
    cagr = float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1.0)

    excess = returns - risk_free / periods_per_year  # excess over the per-period risk-free
    if returns.std() > 0:
        sharpe = float(excess.mean() / returns.std() * np.sqrt(periods_per_year))
    else:
        sharpe = 0.0

    downside = excess[excess < 0]
    if len(downside) > 0 and downside.std() > 0:
        sortino = float(excess.mean() / downside.std() * np.sqrt(periods_per_year))
    else:
        sortino = 0.0

    peak = equity.cummax()
    dd = (equity / peak) - 1.0
    max_dd = float(dd.min())
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else 0.0

    # Equity-curve metrics (no trade list needed — pure geometry on the curve).
    max_dd_duration = _max_underwater_bars(equity)
    if len(returns) > 0:
        best_day = float(returns.max())
        worst_day = float(returns.min())
        avg_daily_return = float(returns.mean())
        win_day_pct = float((returns > 0).mean())
    else:
        best_day = worst_day = avg_daily_return = win_day_pct = 0.0

    return BacktestResult(
        equity=equity,
        returns=returns,
        total_return=total_return,
        cagr=cagr,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=max_dd,
        calmar=calmar,
        max_drawdown_duration=max_dd_duration,
        best_day=best_day,
        worst_day=worst_day,
        avg_daily_return=avg_daily_return,
        win_day_pct=win_day_pct,
    )


def _resolve_periods_per_year(
    periods_per_year: int | None,
    cadence: str | Cadence | None,
    market: str | None,
) -> int:
    """Explicit factor, or one derived from the market calendar — never both."""
    if periods_per_year is not None:
        if cadence is not None or market is not None:
            raise ValueError(
                "compute_metrics got both an explicit periods_per_year and a "
                "cadence/market to derive it from — pick one (the derived factor is "
                "the honest default; the explicit one is for hermetic tests)."
            )
        return periods_per_year
    if market is None:
        if cadence is not None:
            raise ValueError(
                f"cadence={cadence!r} needs a market= to annualize against: the factor "
                "is derived from that market's trading calendar (a minute book on "
                "us.stock and on crypto.spot differ by ~5.4x)."
            )
        return DEFAULT_PERIODS_PER_YEAR
    return CadencePlan.resolve(market, cadence=cadence).require_periods_per_year()


def ulcer_index(equity: pd.Series) -> float:
    """Ulcer Index (Martin) — drawdown risk that penalizes *depth and duration*.

    ``sqrt(mean(dd_t^2))`` over the whole equity curve, where ``dd_t = equity_t / peak_t - 1`` is
    the running (fractional) drawdown. Unlike ``max_drawdown`` (a single worst point), a drawdown
    that is *deeper* or *longer* both raise the index — the right risk measure for a book whose
    risk is managed by drawdown stop-outs. A monotonically rising (or constant) curve scores 0;
    an empty / single-point series is 0."""
    eq = equity.dropna()
    if len(eq) < 2:
        return 0.0
    dd = (eq / eq.cummax() - 1.0).to_numpy(dtype=float)
    return float(np.sqrt(np.mean(dd**2)))


def martin_ratio(equity: pd.Series, periods_per_year: int = 252) -> float:
    """Martin ratio (Ulcer Performance Index) — CAGR per unit of Ulcer Index.

    The drawdown-path analog of Calmar: ``CAGR / ulcer_index``. Where Calmar divides by the single
    worst drawdown, this divides by the RMS of the whole underwater path, so it rewards growth that
    stays close to its high-water mark. A book that never drops below its high-water mark (Ulcer 0)
    has infinitely good drawdown-adjusted growth, so a profitable one returns ``inf`` (a flat one
    returns 0)."""
    eq = equity.dropna()
    if len(eq) < 2:
        return 0.0
    years = max(len(eq) / periods_per_year, 1e-9)
    cagr = float((eq.iloc[-1] / eq.iloc[0]) ** (1.0 / years) - 1.0)
    ui = ulcer_index(eq)
    if ui <= 0.0:  # no drawdown: undefined denominator -> infinitely good if it grew, else flat
        return float("inf") if cagr > 0.0 else 0.0
    return cagr / ui


def _max_underwater_bars(equity: pd.Series) -> int:
    """Longest run of consecutive bars spent strictly below a prior peak.

    A bar is "underwater" when equity is below the running maximum. The metric
    is the length (in bars) of the longest such run; a trailing run that never
    recovers by the end of the series counts as a truncated lower bound.
    """
    underwater = equity < equity.cummax()
    longest = 0
    current = 0
    for flag in underwater.to_numpy():
        if flag:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)
