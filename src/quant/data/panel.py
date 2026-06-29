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
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import pandas as pd

if TYPE_CHECKING:
    from quant.data.universe import SP500Universe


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
