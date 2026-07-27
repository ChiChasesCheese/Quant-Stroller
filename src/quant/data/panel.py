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


def ohlcv_panels(
    market: str,
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
    codes: list[str] | None = None,
    cn_universe: str = "hs300+zz500",
    audit: bool = True,
) -> dict[str, pd.DataFrame]:
    """One L2 OHLCV entry point across markets — callers stop branching per market.

    Returns aligned ``{open,high,low,close,volume,vwap}`` for ``market`` with the
    correct per-market layering behind the seam:

    * ``cn.stock`` → :func:`quant.data.cn_ashare.cn_ohlcv_panels` (jqdata pre_close,
      survivorship-free, PIT-masked);
    * ``us.stock`` → :func:`us_ohlcv_panels` (lake L1 adjusted + SP500 PIT mask + clean);
    * ``fx.spot`` / ``crypto.spot`` → the lake basket (adjusted L1 + clean; a fixed
      basket has no index-membership/survivorship concept, so no PIT mask).

    Mining, gating and deployment all call this, so they share one universe per market.
    """
    if market == "cn.stock":
        from quant.data.cn_ashare import cn_ohlcv_panels

        panels = cn_ohlcv_panels(cn_universe, start=start, end=end)
    elif market == "us.stock":
        panels = us_ohlcv_panels(start, end, raw_root=raw_root, universe=universe)
    elif market in ("fx.spot", "crypto.spot"):
        if not codes:
            raise ValueError(
                f"{market} needs an explicit codes=[...] basket (a fixed basket has no "
                "index-membership concept to default to) — an empty basket would silently "
                "return empty panels"
            )
        exchange = "FOREX" if market == "fx.spot" else "CC"
        panels = _raw_basket_panels(exchange, codes, raw_root=raw_root, start=start, end=end)
    else:
        raise ValueError(f"no L2 ohlcv_panels for market {market!r}")

    if audit:
        # hard gate on the default read path: a phantom split move / non-positive print in a
        # supposedly adjusted panel makes every downstream return fiction — fail loud here
        # rather than let it reach a backtest. Opt out with audit=False for raw inspection.
        from quant.data.quality import audit_panels

        audit_panels(panels).raise_if_failed()
    return panels


def _rescale_prices(field: pd.DataFrame, scale: pd.DataFrame, name: str) -> pd.DataFrame:
    """Apply the artifact repair's price multiplier to a *price* field (qs-yhs1).

    ``open/high/low`` must be back-adjusted by the same factor as ``close``, else a rescaled
    close would sit outside its own unrescaled high/low. ``volume`` is a share count, not a
    price, and is left alone (the repaired cells are NaN'd by the shared cell mask anyway)."""
    if name == "volume" or scale.empty:
        return field
    return field * scale.reindex(index=field.index, columns=field.columns)


def _raw_basket_panels(
    exchange: str,
    codes: list[str],
    *,
    raw_root: str | Path | None,
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """L2 for a fixed basket (FX/crypto): lake L1 (adjusted) + clean, no PIT mask."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels

    panels = raw_ohlcv_panels(exchange, codes, root=raw_root, start=start, end=end)
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if panels["close"].empty:
        return empty
    # qs-yhs1: date-local adjustment repair BEFORE the cleaner, so an unadjusted split costs one
    # bar's return instead of the instrument's whole history. ``scale`` carries the same
    # multiplier to open/high/low so the OHLC bar stays internally coherent.
    repaired, scale, _repairs = repair_adjustment_artifacts(panels["close"], panels["volume"])
    cleaned, _n, dropped = clean_panel(repaired)
    cleaned = cleaned[[c for c in cleaned.columns if c not in set(dropped)]]
    cleaned = cleaned.dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell = cleaned.notna()
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out


def us_ohlcv_panels(
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
) -> dict[str, pd.DataFrame]:
    """US L2 OHLCV builder: EODHD lake (L1 adjusted) + SP500 PIT mask + clean.

    The US twin of :func:`quant.data.cn_ashare.cn_ohlcv_panels`. Composes the three
    layers explicitly and in order:

    * **L1** — :func:`quant.data.raw.raw_ohlcv_panels` reads the archived lake on the
      adjusted basis (splits/dividends/spinoffs folded; the MO-class phantom is gone);
    * **L2 mask** — :class:`SP500Universe`'s point-in-time membership matrix NaNs any
      cell for a date the ticker was not an index member (survivorship-free: a name
      that later left the index is held only while it belonged, then liquidated);
    * **L2 clean** — :func:`quant.data.artifacts.clean_panel` drops whole-ticker
      garbage feeds and impossible ticks, applied coherently across all OHLCV fields.

    Returns ``{open,high,low,close,volume,vwap}`` on one aligned (date x code) grid, so
    the same universe feeds qlib mining, ``run_experiment`` gating, and deployment —
    no caller re-masks L1 by hand. ``vwap`` is the typical price (H+L+C)/3."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels
    from quant.data.universe import SP500Universe

    uni = universe or SP500Universe()
    codes = uni.tickers_in_range(pd.Timestamp(start), pd.Timestamp(end))
    panels = raw_ohlcv_panels("US", codes, root=raw_root, start=start, end=end)
    close = panels["close"]
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if close.empty:
        return empty
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    members = uni.membership_matrix(idx).reindex(columns=close.columns, fill_value=False)
    # qs-yhs1: repair adjustment artifacts per DATE before cleaning. A leaked split / spinoff
    # step / terminal merger print used to cost the name its entire history (whole-ticker
    # exclusion) — an outcome-correlated edit, since the criterion is a realized return and the
    # names it deletes are disproportionately the merger delistings a survivorship-free panel
    # exists to carry. The volume panel supplies the evidence that separates artifact from event.
    masked_close = close.where(members)
    masked_volume = panels["volume"].reindex(columns=close.columns).where(members)
    repaired, scale, _repairs = repair_adjustment_artifacts(masked_close, masked_volume)
    cleaned, _n, dropped = clean_panel(repaired)
    keep_cols = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep_cols].dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell_mask = cleaned.notna()  # PIT + clean, coherent across fields
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell_mask)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out
