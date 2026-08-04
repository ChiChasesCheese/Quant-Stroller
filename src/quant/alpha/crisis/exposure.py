"""Turn a state into an exposure path, and score it against the honest baselines.

The bar a de-risking overlay has to clear is *not* buy-and-hold. Mechanical
price-path rules — stay out below the 200-day average, scale by trailing
volatility, stand down near a 12-month high — already cut drawdown substantially,
because they are computed from the very price path whose drawdowns they are
being scored on. Any exogenous crisis signal has to prove it carries information
those rules do not already contain. The prior campaign's three candidates all
failed exactly there, and one of them (issuance) turned out to be the near-high
guard wearing a costume.

Everything here lags exposure by one bar: a state read at ``t`` can only change
the position from ``t+1``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1.0


def apply_exposure(
    returns: pd.Series, exposure: pd.Series, *, cost_bps: float = 5.0, cash_rate: float = 0.0
) -> pd.Series:
    """Net strategy returns from a ``[0, 1]`` exposure path, turnover costed.

    ``cost_bps`` is charged on the *change* in exposure, which is the only cost
    an overlay actually incurs and the one most overlay studies quietly omit.
    ``cash_rate`` is the annualized return on the un-invested part; leaving it at
    zero is the conservative choice and keeps the comparison about risk, not
    about how generous the assumed bill rate is.
    """
    weight = exposure.reindex(returns.index).ffill().clip(0.0, 1.0).shift(1).fillna(0.0)
    turnover = weight.diff().abs().fillna(weight.abs())
    gross = weight * returns.fillna(0.0) + (1.0 - weight) * (cash_rate / TRADING_DAYS)
    return gross - turnover * (cost_bps / 1e4)


METRIC_KEYS = (
    "cagr",
    "sharpe",
    "sortino",
    "calmar",
    "vol",
    "downside_vol",
    "max_dd",
    "cvar05",
    "ulcer",
)


def metrics(returns: pd.Series) -> dict[str, float]:
    """Full risk-return summary, reported together so neither side can be cherry-picked.

    An exposure overlay always buys a smaller drawdown *with* return. Reporting
    only drawdown makes every overlay look good; reporting only Sharpe hides the
    ones that genuinely reduce ruin risk. So both come out of one call, and
    downstream code is expected to quote them together.

    **Sortino** is the ratio that actually matches the intent here. Sharpe
    penalises upside volatility identically to downside, which is exactly wrong
    for a rule whose whole purpose is to cut the left tail while staying in the
    market for the right one; Sortino divides by downside deviation only. Both
    are reported, because a rule that wins on Sortino and loses on Sharpe is
    telling you it suppressed upside too — that is information, not noise.
    """
    clean = returns.dropna()
    if clean.empty:
        return dict.fromkeys(METRIC_KEYS, float("nan"))
    equity = (1.0 + clean).cumprod()
    years = len(clean) / TRADING_DAYS
    drawdown = _drawdown(equity)
    tail = clean[clean <= clean.quantile(0.05)]
    vol = float(clean.std() * np.sqrt(TRADING_DAYS))
    # Downside deviation about zero, the convention that keeps Sortino comparable
    # across policies with different mean returns.
    downside = float(np.sqrt((clean.clip(upper=0.0) ** 2).mean()) * np.sqrt(TRADING_DAYS))
    cagr = float(equity.iloc[-1] ** (1.0 / years) - 1.0) if years > 0 else float("nan")
    annual_mean = float(clean.mean() * TRADING_DAYS)
    max_dd = float(drawdown.min())
    return {
        "cagr": cagr,
        "sharpe": (annual_mean / vol) if vol else 0.0,
        "sortino": (annual_mean / downside) if downside else float("nan"),
        "calmar": (cagr / abs(max_dd)) if max_dd else float("nan"),
        "vol": vol,
        "downside_vol": downside,
        "max_dd": max_dd,
        "cvar05": float(tail.mean()) if len(tail) else float("nan"),
        "ulcer": float(np.sqrt((drawdown**2).mean())),
    }


# --------------------------------------------------------------------------- #
# The baselines that must be beaten
# --------------------------------------------------------------------------- #


def ma200_exposure(close: pd.Series, *, window: int = 200) -> pd.Series:
    """Fully invested above the moving average, flat below. The classic."""
    return (close > close.rolling(window).mean()).astype("float64").rename("ma200")


def vol_target_exposure(
    close: pd.Series, *, target: float = 0.12, window: int = 21, cap: float = 1.0
) -> pd.Series:
    """Scale exposure to a constant volatility target."""
    realized = np.log(close.astype("float64")).diff().rolling(window).std() * np.sqrt(TRADING_DAYS)
    return (target / realized).clip(0.0, cap).rename("vol_target")


def near_high_exposure(close: pd.Series, *, window: int = 252, band: float = 0.02) -> pd.Series:
    """De-risk when within ``band`` of the trailing high — the confounder guard.

    Pre-declared, not invented after the fact: bubbles, issuance blitzes, retail
    manias and unanimous forecasts all cluster near highs, so a crisis state must
    show it adds something beyond "the market is near a high" or it is just this
    baseline with extra steps.
    """
    high = close.rolling(window).max()
    return (close < high * (1.0 - band)).astype("float64").rename("near_high")


def buy_and_hold_exposure(close: pd.Series) -> pd.Series:
    return pd.Series(1.0, index=close.index, name="buy_and_hold")


def compare(
    close: pd.Series,
    candidate: pd.Series,
    *,
    cost_bps: float = 5.0,
    label: str = "crisis_state",
) -> pd.DataFrame:
    """Score ``candidate`` exposure against buy-and-hold and the three baselines.

    Returns one row per policy with the risk metrics plus the deltas that decide
    the verdict: improvement in max drawdown and in CVaR relative to holding.
    """
    returns = close.astype("float64").pct_change(fill_method=None)
    policies = {
        "buy_and_hold": buy_and_hold_exposure(close),
        "ma200": ma200_exposure(close),
        "vol_target": vol_target_exposure(close),
        "near_high": near_high_exposure(close),
        label: candidate,
    }
    rows = []
    for name, exposure in policies.items():
        net = apply_exposure(returns, exposure, cost_bps=cost_bps)
        row = {"policy": name} | metrics(net)
        row["avg_exposure"] = float(exposure.reindex(returns.index).ffill().clip(0.0, 1.0).mean())
        rows.append(row)
    frame = pd.DataFrame(rows).set_index("policy")
    hold = frame.loc["buy_and_hold"]
    frame["d_max_dd"] = frame["max_dd"] - hold["max_dd"]  # positive = shallower
    frame["d_cvar05"] = frame["cvar05"] - hold["cvar05"]
    frame["d_sharpe"] = frame["sharpe"] - hold["sharpe"]
    return frame


def per_event_drawdown(
    close: pd.Series,
    policies: dict[str, pd.Series],
    events: list[object],
    *,
    cost_bps: float = 5.0,
) -> pd.DataFrame:
    """Peak-to-trough drawdown of each policy through each crisis, side by side.

    A single sample-wide max drawdown is a one-observation statistic: on a US
    series starting in 1926 it is entirely decided by 1929-32, which sits inside
    the warmup of any slow-moving state and so silently scores warmup length
    rather than signal quality. Per-event drawdowns turn the same data into as
    many observations as there were crises, which is the whole reason for
    reaching back a century in the first place.
    """
    returns = close.astype("float64").pct_change(fill_method=None)
    rows = []
    for event in events:
        peak, trough = event.peak, event.trough  # type: ignore[attr-defined]
        row: dict[str, object] = {
            "peak": str(peak.date()),
            "trough": str(trough.date()),
            "depth": event.depth,  # type: ignore[attr-defined]
        }
        for name, exposure in policies.items():
            net = apply_exposure(returns, exposure, cost_bps=cost_bps).loc[peak:trough]
            equity = (1.0 + net.fillna(0.0)).cumprod()
            row[name] = float((equity / equity.cummax() - 1.0).min())
        rows.append(row)
    return pd.DataFrame(rows)
