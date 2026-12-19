"""Descriptive flow state — where money **is**, not where it will go.

The predictive study is REJECT across every tradeable target (12/12 gate verdicts, see
``research/macroflow/README.md``), and that verdict is what this module exists to respect:
it forecasts nothing. It answers three questions a monitor can honestly answer from data
already published:

* **Level** — how much central-bank money is out there, and is it being added or drained?
  (Fed net liquidity = assets - TGA - RRP; global M2 in USD; reserve balances.)
* **Stress** — what does it cost to fund a position right now? (SOFR-IORB, HY OAS, MOVE, VIX.)
* **Realized flow** — which way capital actually moved, measured as the relative return of two
  legs that money has to choose between (EM vs US, credit vs duration, crypto vs equity).
  A relative return is not a proxy for flow: over any window it *is* the realized net
  preference of the marginal dollar, priced.

Every gauge carries a trailing percentile, because a level nobody can rank is not
information — "net liquidity is $6.1tn" says nothing; "97th percentile of the last 3 years"
says something. Percentiles are trailing and causal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

Group = Literal["liquidity", "money", "funding", "stress"]

_PCT_WINDOW = 756  # ~3 years of business days
_MONTH = 21


@dataclass(frozen=True)
class Gauge:
    key: str
    label: str
    group: Group
    unit: str
    #: how to build the level series from the raw level panel
    kind: Literal["net_liquidity", "global_m2", "spread", "series"]
    series: tuple[str, ...] = ()
    #: change window in business days
    change_days: int = _MONTH
    #: True when a *rising* value means more liquidity / less stress (drives the UI colour)
    up_is_easier: bool = True


GAUGES: tuple[Gauge, ...] = (
    Gauge("net_liquidity", "美联储净流动性", "liquidity", "$mn", "net_liquidity", change_days=63),
    Gauge("fed_assets", "美联储总资产", "liquidity", "$mn", "series", ("FED_WALCL",), 63),
    Gauge("tga", "财政部一般账户 (TGA)", "liquidity", "$mn", "series", ("US_TGA",), 21, False),
    Gauge("rrp", "隔夜逆回购 (RRP)", "liquidity", "$bn", "series", ("FED_RRP",), 21, False),
    Gauge("reserves", "准备金余额", "liquidity", "$mn", "series", ("FED_RESERVES",), 63),
    Gauge("global_m2", "全球 M2 (折美元)", "money", "$bn", "global_m2", change_days=252),
    Gauge("m2_us", "美国 M2", "money", "$bn", "series", ("M2_US",), 252),
    Gauge("m2_cn", "中国 M2", "money", "CNY 亿", "series", ("M2_CN",), 252),
    Gauge("stablecoin", "稳定币总市值", "money", "USD", "series", ("STABLECOIN_MCAP",), 90),
    Gauge(
        "sofr_iorb",
        "SOFR - IORB (回购压力)",
        "funding",
        "pp",
        "spread",
        ("SOFR", "IORB"),
        21,
        False,
    ),
    Gauge("term_spread", "10y - 2y 期限利差", "funding", "pp", "spread", ("UST10Y", "UST2Y"), 63),
    Gauge("hy_oas", "高收益债利差 (OAS)", "stress", "pp", "series", ("HY_OAS",), 21, False),
    Gauge("move", "MOVE (利率波动)", "stress", "index", "series", ("MOVE",), 21, False),
    Gauge("vix", "VIX (股票波动)", "stress", "index", "series", ("VIX",), 21, False),
)


@dataclass(frozen=True)
class FlowPair:
    """Two legs the marginal dollar chooses between; the relative return is the realized flow."""

    key: str
    label: str
    long_leg: str
    short_leg: str
    note: str = ""


REALIZED_PAIRS: tuple[FlowPair, ...] = (
    FlowPair("em_vs_us", "新兴市场 vs 美国股票", "EEM", "SPX", "钱在往美国外面走还是回流美国"),
    FlowPair("credit_vs_duration", "信用 vs 久期", "HYG", "LQD", "承担信用风险还是躲进高评级"),
    FlowPair("crypto_vs_equity", "加密 vs 股票", "BTC", "SPX", "风险偏好的最边缘一档"),
    FlowPair("equity_vs_dollar", "股票 vs 美元", "SPX", "DXY", "离开现金去承担风险,还是相反"),
)


@dataclass(frozen=True)
class FlowState:
    asof: str
    gauges: dict[str, dict[str, Any]]


def trailing_percentile(s: pd.Series, window: int = _PCT_WINDOW) -> float:
    """Where today's value sits inside the trailing ``window`` — in [0, 1], NaN when empty.

    Trailing and causal: only the last ``window`` observations up to and including today are
    ranked, so a crisis print from five years ago cannot make today look normal.
    """
    clean = s.dropna()
    if clean.empty:
        return float("nan")
    tail = clean.iloc[-window:]
    if len(tail) < 2:
        return float("nan")
    return float((tail <= tail.iloc[-1]).mean())


def _col(levels: pd.DataFrame, name: str) -> pd.Series | None:
    if name not in levels.columns:
        return None
    s = levels[name].dropna()
    return s if not s.empty else None


def _level_series(levels: pd.DataFrame, g: Gauge) -> pd.Series | None:
    if g.kind == "series":
        return _col(levels, g.series[0])
    if g.kind == "spread":
        a, b = _col(levels, g.series[0]), _col(levels, g.series[1])
        if a is None or b is None:
            return None
        out = (a.reindex(levels.index).ffill() - b.reindex(levels.index).ffill()).dropna()
        return out if not out.empty else None
    if g.kind == "net_liquidity":
        w, t, r = (_col(levels, k) for k in ("FED_WALCL", "US_TGA", "FED_RRP"))
        if w is None or t is None or r is None:
            return None
        idx = levels.index
        out = (
            w.reindex(idx).ffill() - t.reindex(idx).ffill() - r.reindex(idx).ffill() * 1_000.0
        ).dropna()
        return out if not out.empty else None
    # global_m2: local-currency aggregates converted to USD billions
    us = _col(levels, "M2_US")
    if us is None:
        return None
    idx = levels.index

    def conv(sid: str, scale: float, fx: str, invert: bool) -> pd.Series:
        s, f = _col(levels, sid), _col(levels, fx)
        if s is None or f is None:
            return pd.Series(np.nan, index=idx)
        v = s.reindex(idx).ffill() * scale
        rate = f.reindex(idx).ffill()
        return v / rate if invert else v * rate

    parts = [
        us.reindex(idx).ffill(),
        conv("M2_EA", 1 / 1_000.0, "EURUSD", False),
        conv("M2_JP", 1 / 1_000.0, "USDJPY", True),
        conv("M2_CN", 1 / 10.0, "USDCNY", True),
    ]
    out = pd.concat(parts, axis=1).sum(axis=1, min_count=2).dropna()
    return out if not out.empty else None


def _empty_gauge(g: Gauge) -> dict[str, Any]:
    return {
        "label": g.label,
        "group": g.group,
        "unit": g.unit,
        "value": None,
        "percentile": None,
        "change": None,
        "change_days": g.change_days,
        "direction": None,
        "easier": None,
        "up_is_easier": g.up_is_easier,
    }


def flow_state(levels: pd.DataFrame, *, pct_window: int = _PCT_WINDOW) -> FlowState:
    """Current reading, trailing percentile and recent change for every declared gauge."""
    asof = str(pd.DatetimeIndex(levels.index)[-1].date()) if len(levels.index) else ""
    out: dict[str, dict[str, Any]] = {}
    for g in GAUGES:
        s = _level_series(levels, g)
        if s is None:
            out[g.key] = _empty_gauge(g)
            continue
        value = float(s.iloc[-1])
        # The change window is in BUSINESS DAYS, so the series has to reach the panel's daily
        # grid before we step back. Stepping back inside the raw (dropna'd) series counts
        # *prints*, and for a monthly aggregate 252 prints is 21 years — that is what rendered
        # "US M2 +16,642 over 252d" on a base of 23,155.
        daily = s.reindex(pd.DatetimeIndex(levels.index).union(s.index)).ffill()
        daily = daily.reindex(pd.DatetimeIndex(levels.index)).dropna()
        prev = float(daily.iloc[-g.change_days - 1]) if len(daily) > g.change_days else float("nan")
        change = value - prev if np.isfinite(prev) else float("nan")
        direction = None if not np.isfinite(change) else ("up" if change > 0 else "down")
        easier = None
        if direction is not None:
            easier = (direction == "up") == g.up_is_easier
        pct = trailing_percentile(s, pct_window)
        out[g.key] = {
            "label": g.label,
            "group": g.group,
            "unit": g.unit,
            "value": value,
            "percentile": None if np.isnan(pct) else pct,
            "change": None if not np.isfinite(change) else change,
            "change_days": g.change_days,
            "direction": direction,
            "easier": easier,
            "up_is_easier": g.up_is_easier,
        }
    return FlowState(asof=asof, gauges=out)


def _rel(levels: pd.DataFrame, long_leg: str, short_leg: str, days: int) -> float | None:
    a, b = _col(levels, long_leg), _col(levels, short_leg)
    if a is None or b is None:
        return None
    idx = levels.index
    la = np.log(a.reindex(idx).ffill())
    lb = np.log(b.reindex(idx).ffill())
    both = pd.concat([la, lb], axis=1).dropna()
    if len(both) <= days:
        return None
    la, lb = both.iloc[:, 0], both.iloc[:, 1]
    return float((la.iloc[-1] - la.iloc[-days - 1]) - (lb.iloc[-1] - lb.iloc[-days - 1]))


def realized_flows(levels: pd.DataFrame) -> list[dict[str, Any]]:
    """Which way capital actually moved, over 1 / 3 / 12 months. Descriptive, never forward."""
    rows: list[dict[str, Any]] = []
    for p in REALIZED_PAIRS:
        rows.append(
            {
                "key": p.key,
                "label": p.label,
                "long_leg": p.long_leg,
                "short_leg": p.short_leg,
                "note": p.note,
                "r_1m": _rel(levels, p.long_leg, p.short_leg, _MONTH),
                "r_3m": _rel(levels, p.long_leg, p.short_leg, _MONTH * 3),
                "r_12m": _rel(levels, p.long_leg, p.short_leg, 252),
            }
        )
    return rows
