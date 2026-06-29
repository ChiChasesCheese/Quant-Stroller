"""Market-structure layer — turn a *desired* weight panel into an *achievable* one.

Equity markets impose structural constraints a naive backtest ignores: China A-shares
can't be shorted by retail, have ±10% daily price limits (you can't buy at limit-up or
sell at limit-down), and settle T+1 (shares bought today can't be sold until the next day).
This layer applies those rules **causally** so a cross-sectional factor is tested as a real
account would trade it, not as an idealized one.

It is built to drop into the gated research pipeline as a ``construct=`` hook
(`run_experiment(construct=MarketStructure.from_market("cn.stock").as_construct())`), so the
rules compose with the signal and are checked for lookahead by the truncation-invariance
gate — no engine changes. Rules are read from ``config/markets/<market>.yaml`` (`trading:`),
so US (`allow_short: true`, no limit) is a no-op and behavior there is unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from quant.config import market_config

ConstructFn = Callable[[pd.DataFrame, dict[str, pd.DataFrame]], pd.DataFrame]


class TradeMode(StrEnum):
    """The directionality a signal trades — the configurable knob (freqtrade's ``can_short``).

    A strategy declares its intent; a market declares what it supports (``allow_short``). The
    experiment layer checks the two *up front* (see ``trade_mode_gate``) instead of silently
    dropping shorts and leaving you to discover the un-tradeable headline after the fact."""

    LONG_ONLY = "long_only"
    LONG_SHORT = "long_short"
    SHORT_ONLY = "short_only"


def weights_mode(weights: pd.DataFrame, *, tol: float = 1e-9) -> TradeMode:
    """Classify the directionality a (date x asset) weight panel actually uses."""
    arr = weights.to_numpy()
    has_long = bool((arr > tol).any())
    has_short = bool((arr < -tol).any())
    if has_long and has_short:
        return TradeMode.LONG_SHORT
    if has_short:
        return TradeMode.SHORT_ONLY
    return TradeMode.LONG_ONLY


def short_gross_fraction(weights: pd.DataFrame, *, tol: float = 1e-9) -> float:
    """Fraction of gross exposure that is short — how much of the book a no-short market drops."""
    gross = float(weights.abs().to_numpy().sum())
    if gross <= tol:
        return 0.0
    short = float(weights.clip(upper=0.0).abs().to_numpy().sum())
    return short / gross


@dataclass(frozen=True)
class MarketStructure:
    """Per-market trading constraints. Defaults are permissive (a no-op, like US equities)."""

    allow_short: bool = True
    price_limit_pct: float | None = None
    same_day_resell: bool = True

    @classmethod
    def from_market(cls, market_full: str) -> MarketStructure:
        """Read the ``trading:`` block of ``config/markets/<market>.yaml`` (e.g. ``cn.stock``)."""
        trading = market_config(market_full).get("trading", {})
        return cls(
            allow_short=bool(trading.get("allow_short", True)),
            price_limit_pct=trading.get("price_limit_pct"),
            same_day_resell=bool(trading.get("same_day_resell", True)),
        )

    @property
    def max_mode(self) -> TradeMode:
        """The most permissive directionality this market allows."""
        return TradeMode.LONG_SHORT if self.allow_short else TradeMode.LONG_ONLY

    def supports(self, mode: TradeMode) -> bool:
        """Whether a signal trading ``mode`` is achievable here (shorting needs ``allow_short``)."""
        if mode in (TradeMode.LONG_SHORT, TradeMode.SHORT_ONLY):
            return self.allow_short
        return True

    def enforce(self, weights: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        """Constrain a (date x asset) weight panel to what this market actually allows.

        No-short clips longs-only; the price limit carries the prior tradeable weight on any
        day a name moved by ≥ the limit (limit-up/down → no fill). Causal: the limit test
        uses today's close vs yesterday's, both known at the close you trade on. (T+1 is a
        no-op at daily granularity — see :func:`enforce_t_plus_1_intraday` for intraday.)"""
        w = weights
        if not self.allow_short:
            w = w.clip(lower=0.0)
        if self.price_limit_pct is not None:
            limit_day = close.pct_change(fill_method=None).abs() >= self.price_limit_pct
            limit_day = limit_day.reindex_like(w).fillna(False)
            w = w.mask(limit_day).ffill().fillna(0.0)
        return w

    def as_construct(self) -> ConstructFn:
        """Adapter for ``run_experiment(construct=...)`` — applies :meth:`enforce`."""

        def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return self.enforce(weights, bundle["close"])

        return _construct


def enforce_t_plus_1_intraday(weights: pd.DataFrame, index: pd.DatetimeIndex) -> pd.DataFrame:
    """T+1 for intraday panels: within a trading day a position may only ratchet up.

    Conservative model — shares bought today can't be resold today, so within each calendar
    day the weight is the running max of the desired weight. This also forbids selling
    *prior* holdings intraday (a faithful buy/sell-decomposed model is a follow-up), but it
    never permits an illegal same-day resell. A no-op at daily granularity (one bar per day)."""
    day = pd.DatetimeIndex(index).normalize()
    return weights.groupby(day).cummax()
