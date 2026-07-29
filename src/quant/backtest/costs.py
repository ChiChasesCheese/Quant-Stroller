"""Realistic, per-asset transaction-cost models — reusable across backtests.

A flat fee (e.g. 5bps for every name every day) is a blunt instrument: it overstates
cost for mega-liquid large-caps (~1bp) and understates it for thin names. These
estimators produce a per-(date, asset) one-way cost in basis points from data we
already have (OHLCV), built from two standard, public formulas:

- bid/ask spread: Corwin & Schultz (2012) high-low estimator — recovers the spread
  from the daily high/low range, no quote data needed.
- market impact: the square-root law (Almgren, Bouchaud, Kyle) — impact grows with
  the square root of participation (order value / average daily dollar volume).

The explicit seam is :class:`CostModel` (``cost(weight_change, bars) -> Series``) —
the sole **portfolio-drag** interface for VectorEngine / ``run_experiment``.
Distinct from :mod:`quant.core.cost_model` (measurement SoT / CSV profiles).

Adapters: :class:`FlatCost`, :class:`PanelCost`, :class:`RealisticCost`,
:class:`ProfileCost` (wraps measured ``cost_profile``), :class:`ExecutionStyleCost`
(wraps :class:`~quant.backtest.execution.ExecutionModel` signed bps).
``run_experiment(..., cost_model=)`` or ``fee_bps=`` (lifted via :func:`as_cost_model`)
both land here. Parameters are literature priors fixed up front — never tuned to a
result.

Reserved future adapter axis: HTB / borrow-fee (qs-1yp.12); crisis spread mult (qs-g7i).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd

_DEN = 3.0 - 2.0 * np.sqrt(2.0)  # Corwin-Schultz denominator constant


@runtime_checkable
class CostModel(Protocol):
    """Turn absolute weight change into a per-bar portfolio cost drag (fraction).

    ``weight_change`` is already ``|Δw|`` (as produced by ``VectorEngine``). Return a
    Series aligned to its index: portfolio return subtraction for that bar.

    Adapters today: :class:`FlatCost`, :class:`PanelCost`, :class:`RealisticCost`,
    :class:`ProfileCost`, :class:`ExecutionStyleCost`.
    Reserved future axis: HTB / borrow-fee (qs-1yp.12); crisis spread (qs-g7i).
    """

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series: ...


class FlatCost:
    """Constant one-way cost in bps (academic default is 5.0)."""

    def __init__(self, bps: float) -> None:
        self.bps = float(bps)

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        del bars  # flat — no bar dependence
        return weight_change.sum(axis=1) * (self.bps / 1e4)


class PanelCost:
    """Precomputed per-(date, asset) one-way cost panel in bps."""

    def __init__(self, bps: pd.DataFrame) -> None:
        self.bps = bps

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        del bars
        fee = (
            self.bps.reindex(index=weight_change.index, columns=weight_change.columns).fillna(0.0)
            / 1e4
        )
        return (weight_change * fee).sum(axis=1)


class RealisticCost:
    """Corwin-Schultz half-spread + square-root impact, computed from OHLCV bars."""

    def __init__(
        self,
        *,
        aum: float = 1e7,
        min_bps: float = 0.5,
        impact_coef: float = 0.1,
        spread_bps: float | None = None,
    ) -> None:
        self.aum = aum
        self.min_bps = min_bps
        self.impact_coef = impact_coef
        self.spread_bps = spread_bps

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        panel = realistic_cost_bps(
            bars["high"],
            bars["low"],
            bars["close"],
            bars["volume"],
            aum=self.aum,
            min_bps=self.min_bps,
            impact_coef=self.impact_coef,
            spread_bps=self.spread_bps,
        )
        fee = (
            panel.reindex(index=weight_change.index, columns=weight_change.columns).fillna(0.0)
            / 1e4
        )
        return (weight_change * fee).sum(axis=1)


class ProfileCost:
    """Adapter: :func:`quant.core.cost_model.cost_profile` → portfolio-drag :class:`CostModel`.

    Measurement SoT stays in ``core.cost_model``; this module is the research seam. ``cadence``
    (default ``"daily"``, unchanged behavior) selects which execution-frequency calibration to
    read — pass ``cadence="minute"`` for a minute-frequency book (qs-uci7); an unmeasured
    ``(market, cadence)`` raises rather than silently reusing the daily numbers.
    """

    def __init__(self, market: str, scenario: str = "central", *, cadence: str = "daily") -> None:
        from quant.core.cost_model import cost_profile

        self.market = market
        self.scenario = scenario
        self.cadence = cadence
        self.bps = float(cost_profile(market, cadence=cadence).one_way_bps(scenario))

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        del bars
        return weight_change.sum(axis=1) * (self.bps / 1e4)


class ExecutionStyleCost:
    """Adapter: :class:`~quant.backtest.execution.ExecutionModel` → :class:`CostModel`.

    Bridges maker/taker style pricing (signed bps) onto the portfolio-drag seam
    without a third ``fee_bps=`` hand path. Prefer
    ``ExecutionPolicy(...).to_execution_model(market)`` then wrap here.
    """

    def __init__(self, model: object) -> None:
        cost_bps = getattr(model, "cost_bps", None)
        if not callable(cost_bps):
            raise TypeError("ExecutionStyleCost expects an ExecutionModel-like with cost_bps()")
        self.bps = float(cost_bps())

    def cost(self, weight_change: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> pd.Series:
        del bars
        return weight_change.sum(axis=1) * (self.bps / 1e4)


def as_cost_model(fee_bps: float | pd.DataFrame) -> CostModel:
    """Lift ``fee_bps`` (float or panel, in bps) into a :class:`CostModel`.

    This is where the former ``isinstance(fee, DataFrame)`` fork lives — adapters
    own the multiply shape; callers and the engine stay branch-free.
    """
    if isinstance(fee_bps, pd.DataFrame):
        return PanelCost(fee_bps)
    return FlatCost(float(fee_bps))


def fee_fraction_as_cost_model(fee: float | pd.DataFrame) -> CostModel:
    """Lift an engine-level *fraction* fee (``bps / 1e4``) into a :class:`CostModel`."""
    if isinstance(fee, pd.DataFrame):
        return PanelCost(fee * 1e4)
    return FlatCost(float(fee) * 1e4)


def corwin_schultz_spread_bps(
    high: pd.DataFrame, low: pd.DataFrame, *, window: int = 21, min_bps: float = 0.5
) -> pd.DataFrame:
    """One-way (half) bid-ask spread in bps, Corwin-Schultz (2012), rolling-averaged.

    Uses each day and the prior day (causal). Negative point estimates are floored at
    0 before averaging; the final estimate is floored at `min_bps`."""
    hl = np.log(high / low) ** 2
    beta = hl + hl.shift(1)  # two-day sum (t-1, t) — causal
    h2 = high.rolling(2).max()
    l2 = low.rolling(2).min()
    gamma = np.log(h2 / l2) ** 2
    alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / _DEN - np.sqrt(gamma / _DEN)
    spread = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))  # proportional, round-trip
    spread = spread.clip(lower=0.0)
    half_bps = (spread / 2.0) * 1e4  # half-spread (one-way) in bps
    return half_bps.rolling(window, min_periods=1).mean().clip(lower=min_bps)


def sqrt_impact_bps(
    close: pd.DataFrame,
    volume: pd.DataFrame,
    *,
    aum: float = 1e7,
    adv_window: int = 21,
    sigma_window: int = 21,
    coef: float = 0.1,
) -> pd.DataFrame:
    """Square-root market-impact law, in bps, for trading `aum` dollars of a name.

    impact_bps = coef * sigma_daily * sqrt(aum / ADV) * 1e4, where ADV is trailing
    average daily dollar volume and sigma_daily is trailing return volatility. `coef`
    ~0.1 is a standard calibration; impact is AUM/participation dependent (spread is not)."""
    dollar_vol = (close * volume).rolling(adv_window, min_periods=1).mean()
    sigma = close.pct_change(fill_method=None).rolling(sigma_window, min_periods=2).std()
    participation = aum / dollar_vol.replace(0.0, np.nan)
    return coef * sigma * np.sqrt(participation) * 1e4


def realistic_cost_bps(
    high: pd.DataFrame,
    low: pd.DataFrame,
    close: pd.DataFrame,
    volume: pd.DataFrame,
    *,
    aum: float = 1e7,
    min_bps: float = 0.5,
    impact_coef: float = 0.1,
    spread_bps: float | None = None,
) -> pd.DataFrame:
    """Per-(date, asset) one-way cost in bps = half-spread + square-root impact.

    Spread source:
    - `spread_bps=None` (default): Corwin-Schultz, data-driven and time-varying. Good
      cross-sectionally and for less-liquid names, BUT it OVERESTIMATES for very liquid
      large-caps — their daily high-low range is mostly genuine volatility, not the
      ~1bp bid-ask bounce, and CS's vol-correction is imperfect (CS ~10-30bps vs TAQ
      effective ~1-5bps for mega-caps).
    - `spread_bps=<float>`: a fixed half-spread (bps) from a calibration you trust (e.g.
      ~1-2bps for US mega-caps from TAQ studies). Use this for liquid large-cap universes.

    Impact is the square-root law at `aum`. Reusable as the `fee_bps` panel for
    run_experiment."""
    if spread_bps is None:
        spread = corwin_schultz_spread_bps(high, low, min_bps=min_bps)
    else:
        spread = pd.DataFrame(spread_bps, index=close.index, columns=close.columns)
    impact = sqrt_impact_bps(close, volume, aum=aum, coef=impact_coef).fillna(0.0)
    return (spread + impact).clip(lower=min_bps)
