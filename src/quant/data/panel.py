"""UniversePanel — the market-agnostic cross-sectional research contract.

A cross-sectional equity factor only needs two aligned (date x code) panels: an adjusted,
survivorship-free close (non-members NaN) and the point-in-time membership mask. Both the CN
(:func:`quant.data.cn_ashare.cn_panel`) and US (:func:`sp500_panel`) data layers produce that
shape, so a factor written against ``UniversePanel`` runs on either market — the per-market
data dirty-work (jqdata pre_close adjustment vs Yahoo, different index files) stays behind the
respective builders. ``Panel`` is the plain concrete holder adapters return.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import pandas as pd

if TYPE_CHECKING:
    from quant.data.universe import SP500Universe

_OHLCV = ["open", "high", "low", "close", "volume"]


@runtime_checkable
class UniversePanel(Protocol):
    """Aligned (date x code) cross-sectional inputs. ``close`` is adjusted + PIT-masked (non-member
    cells NaN); ``members`` is the boolean point-in-time index-membership mask on the same grid."""

    @property
    def close(self) -> pd.DataFrame: ...

    @property
    def members(self) -> pd.DataFrame: ...


@dataclass(frozen=True)
class Panel:
    """Concrete :class:`UniversePanel` holder — what market adapters return."""

    close: pd.DataFrame
    members: pd.DataFrame


def sp500_panel(
    start: datetime,
    end: datetime,
    *,
    store: object | None = None,
    source: object | None = None,
    universe: SP500Universe | None = None,
) -> Panel:
    """US adapter: the survivorship-free, PIT-masked S&P 500 close panel as a UniversePanel.

    A thin wrapper over :func:`quant.data.universe.sp500_close_panel` (which already returns the
    masked close + membership matrix), so US cross-sectional research uses the same contract as
    CN's :func:`quant.data.cn_ashare.cn_panel`."""
    from quant.data.universe import sp500_close_panel

    close, members, _missing = sp500_close_panel(
        start, end, store=store, source=source, universe=universe
    )
    return Panel(close=close, members=members)


def us_ohlcv_panels(
    start: datetime,
    end: datetime,
    *,
    lake_root: str | Path | None = None,
    universe: SP500Universe | None = None,
) -> dict[str, pd.DataFrame]:
    """US L2 OHLCV builder: EODHD lake (L1 adjusted) + SP500 PIT mask + clean.

    The US twin of :func:`quant.data.cn_ashare.cn_ohlcv_panels`. Composes the three
    layers explicitly and in order:

    * **L1** — :func:`quant.data.lake.lake_ohlcv_panels` reads the archived lake on the
      adjusted basis (splits/dividends/spinoffs folded; the MO-class phantom is gone);
    * **L2 mask** — :class:`SP500Universe`'s point-in-time membership matrix NaNs any
      cell for a date the ticker was not an index member (survivorship-free: a name
      that later left the index is held only while it belonged, then liquidated);
    * **L2 clean** — :func:`quant.data.artifacts.clean_panel` drops whole-ticker
      garbage feeds and impossible ticks, applied coherently across all OHLCV fields.

    Returns ``{open,high,low,close,volume,vwap}`` on one aligned (date x code) grid, so
    the same universe feeds qlib mining, ``run_experiment`` gating, and deployment —
    no caller re-masks L1 by hand. ``vwap`` is the typical price (H+L+C)/3."""
    from quant.data.artifacts import clean_panel
    from quant.data.lake import lake_ohlcv_panels
    from quant.data.universe import SP500Universe

    uni = universe or SP500Universe()
    codes = uni.tickers_in_range(pd.Timestamp(start), pd.Timestamp(end))
    panels = lake_ohlcv_panels("US", codes, root=lake_root, start=start, end=end)
    close = panels["close"]
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if close.empty:
        return empty
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    members = uni.membership_matrix(idx).reindex(columns=close.columns, fill_value=False)
    cleaned, _n, dropped = clean_panel(close.where(members))
    keep_cols = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep_cols].dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell_mask = cleaned.notna()  # PIT + clean, coherent across fields
    out = {
        f: panels[f].reindex(index=cleaned.index, columns=cleaned.columns).where(cell_mask)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out
