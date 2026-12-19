"""DataSource abstract base class.

All vendor adapters (yfinance, alpaca, ccxt, polygon, tushare, ...) implement this."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol

#: The canonical bars schema and the dtype every bars frame carries, empty or not (see
#: :func:`empty_bars`). Insertion order IS the column order, which is load-bearing — the panel
#: builders and ``bars_to_panels`` index positionally in places.
_BAR_DTYPES: dict[str, str] = {
    "ts": "datetime64[ns, UTC]",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "float64",
}


def empty_bars() -> pd.DataFrame:
    """The canonical "no bars for this instrument" frame — six columns, **with dtypes**.

    Every adapter used to build this by hand as ``pd.DataFrame(columns=[...])``, which is
    object-dtype throughout: the ``ts`` of an empty result was NOT the ``datetime64[ns, UTC]``
    a populated one carries. That cost two things, and the second is a dated time-bomb:

    * ``df["ts"].dt`` raises ``AttributeError`` on an empty result, so every caller that wants
      ``.dt.tz`` / ``.dt.normalize()`` has to special-case emptiness first;
    * ``pd.concat([empty, populated])`` emits pandas 2's FutureWarning about empty entries
      participating in dtype determination, and is documented to change behavior in a future
      pandas — at which point a mixed concat starts yielding an object-dtype ``ts`` instead of a
      tz-aware one. Every fan-in that concatenates per-symbol frames (which is how every
      cross-sectional panel is built) sits on that.

    One seam so a fifteenth adapter cannot reintroduce the divergence by writing the obvious
    thing. Returns a fresh frame per call — never share a mutable empty.
    """
    return pd.DataFrame({col: pd.Series(dtype=dt) for col, dt in _BAR_DTYPES.items()})


class DataSource(ABC):
    """Vendor-agnostic market data interface.

    Returned DataFrames always have columns: [ts, open, high, low, close, volume]
    with tz-aware UTC timestamps, sorted ascending.

    **One row per ``ts`` — deduplication is part of the contract, not a defensive nicety**
    (qs-e1nu.21; it was folklore before, implemented by 7 of 14 adapters and *assumed* by all of
    their consumers). Anything that reindexes or joins on ``ts`` — every panel builder, every
    per-symbol fan-in — is silently wrong on a duplicated key, and the sharpest instance was not
    silent at all: ``cn_splice.splice_bars`` read its rebase anchor with ``.loc[anchor]`` and got
    a Series instead of a scalar, taking down the whole A-share seam. Vendors produce repeats
    routinely (a re-sent page/chunk boundary, an archive row written twice, and in
    ``yahoo_chart``'s case a duplicate *manufactured* downstream by flooring two same-day bars
    onto one date key), so this is a normal condition an adapter absorbs, not an input to reject.

    *Which* copy survives is only observable when the two differ, and then the rule is: **the
    later one wins** — a re-sent bar is either identical or a revision, and a revision is what
    the vendor most recently believes. ``eodhd_intraday`` implements exactly that
    (``keep="last"``, pinned by its chunk-boundary test), as do the adapters brought into line
    in qs-e1nu.21 — including ``raw``, which needed it: that zone is a local archive that gets
    re-ingested and EODHD restates ``adjusted_close`` after a corporate action, so its repeats
    genuinely differ, and its ``keep="first"`` was additionally disagreeing with
    ``raw_adjustment_scale``'s ``keep="last"`` on the same file (qs-spuj §2.2's "computed in
    exactly one place" was broken for differing rows). ``ccxt`` / ``gecko`` / ``eodhd_eod`` /
    ``openbb`` still use pandas' default ``keep="first"``; those four talk to *live paginated
    endpoints* where the repeat is a re-sent **closed** candle, i.e. an identical row, so the
    choice is not observable. Do not "unify" those without a recorded payload where the copies
    actually differ — and if you add a vendor whose repeats do differ, keep the later one and
    pin it with such a payload.

    **The five value columns are floating point, and ``volume`` in particular is ``float64``.**
    An ``int64`` column has no representation for NaN, so in an adapter that passes an integer
    vendor volume straight through, "this bar has no volume figure" is simply not expressible —
    the only available value is ``0.0``, which already means something else and something
    important: a halt, a no-trade session, a genuinely untraded name. That is precisely the
    distinction a liquidity screen, a cost model, or a capacity bound is reading the column for.
    Nine of fourteen adapters passed the vendor dtype through until qs-e1nu.21; they cast now,
    and ``tests/data/test_datasource_contract.py`` feeds every adapter an **integer** vendor
    volume so that ``float64`` in the output proves the adapter cast rather than that the
    fixture happened to hand it floats. Only ``volume`` is exercised that way because it is the
    only one vendors actually ship as an integer (a share count); the OHLC columns arrive
    floating point from every vendor in the fleet.

    Be precise about what that bought, because it is one step and not two: the dtype now *can*
    carry NaN, but four adapters still WRITE ``0.0`` for "no volume information" —
    ``openbb.to_bars`` (``fillna(0.0)``), ``polymarket`` (its endpoint has no volume at all),
    ``npz_matrix`` (``np.zeros`` when the matrix ships no volume field) and ``cn_stock`` (when
    the parquet has no volume column). So the ambiguity this paragraph describes is *expressible*
    now, not yet *absent*. Making those four say NaN changes what downstream liquidity screens
    see and belongs in its own ticket, not in a dtype fix.

    An empty result carries these same dtypes — build it with :func:`empty_bars`, never
    ``pd.DataFrame(columns=...)`` (see that function for the pandas-2 concat time-bomb).

    **Timestamp convention (bar-time, see CONTEXT.md)**: ``ts`` MUST be the bar's
    **close** time, and the bar covers the left-open/right-closed interval
    ``(start, end]``. This mirrors NautilusTrader's own contract: sorting and
    look-ahead prevention are keyed on ``ts_init`` (stable sort) alone, ``ts_init``
    for a bar is defined as the close time (the docs' own stated reason is
    "prevents look-ahead bias"), and ``time_bars_interval_type`` defaults to
    ``(start, end]``. Every downstream seam that keys on a bar's timestamp
    (``backtest/book_engine.py``'s ``targets[code].get(int(bar.ts_event))``,
    ``backtest/nautilus_engine.py``'s ``ts = bar.ts_event``, the panel index built
    from ``ts``) assumes this — a vendor whose native timestamp marks the bar's
    *open* instead must be normalized to close time inside the adapter's
    ``fetch_bars``, not left for a downstream reader to guess at. Do not assume a
    new vendor already conforms: verify from its documented API contract, and if
    it does not, shift here (see ``tests/data/test_bar_timestamp_convention.py``,
    parametrized per adapter, for the current per-vendor state — several are
    undocumented/unverified passthroughs, which is a known gap, not a silent
    "probably fine")."""

    name: str = "base"
    supported_markets: tuple[str, ...] = ()

    def supports(self, symbol: Symbol) -> bool:
        return symbol.market_full in self.supported_markets

    @abstractmethod
    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        """Historical OHLCV bars in [start, end], ``ts`` = bar close time (see class
        docstring for the full convention and its Nautilus ``ts_init`` rationale)."""

    async def stream_bars(
        self,
        symbol: Symbol,
        timeframe: str = "1m",
    ) -> AsyncIterator[pd.Series]:
        """Live bar stream. Default: not implemented — subclasses opt in."""
        raise NotImplementedError(f"{self.name} does not support streaming")
        yield  # pragma: no cover — make mypy happy about AsyncIterator
