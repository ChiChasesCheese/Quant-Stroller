"""NpzMatrixSource — global equities / FX / crypto bars from the fornax ``.npz`` matrices.

The fornax ``~/dataset/{stock_data/<country>,fx_data,crypto_data}`` dirs store each market as
``(tickers x times)`` matrices: ``adjusted_close.npz`` (plus optional ``open/high/low/volume``),
a ``timestamps.npy`` date axis and a ``pairs.txt`` ticker list. No per-symbol files, so the
other sources' file-per-code shape does not fit — this adapter turns one row of the matrix into
the canonical bars contract.

One instance serves one market dir (``NpzMatrixSource(root, market_full="us.stock")``). It is
constructed explicitly (like :class:`CNStockSource` on fornax), *not* wired into
``default_source_for`` — the raw npz ``us`` universe is a different vendor/coverage than the
Yahoo ``us.stock`` path and must not silently shadow it.
"""

from __future__ import annotations

from datetime import datetime
from functools import cached_property
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class NpzMatrixSource(DataSource):
    """One fornax ``.npz`` market dir behind the canonical bars/panel contract.

    **Coverage warning — this universe is survivor-biased, and severely so.** The ticker list
    is the vendor's currently-listed snapshot back-filled through history; names that delisted
    are not in ``pairs.txt`` at all. Measured 2026-08-02 on ``~/dataset/stock_data/us``
    (51 687 tickers x 16 778 days, 1962→2026): of the 46 657 names with >= 250 observations,
    the last-observation year takes only **six** distinct values and every one of them is
    >= 2021 — no delisting anywhere in 64 years. Spot checks agree: ENRN, LEH, WCOM, TWTR,
    ATVI, SIVB and FRC are all absent. Only the ``us`` dir has been measured; the other equity
    dirs come off the same vendor pipeline, so assume the same until someone measures them —
    an unmeasured market is not a clean one.

    NaN cells outside a name's quoted history *are* preserved rather than forward-filled, which
    is easy to mistake for delisting coverage. It is not the same property: a fill rule says
    nothing about which tickers made it into the snapshot in the first place.

    Consequences for use. The bias inflates results, so it is safe behind an already-negative
    verdict but not behind a positive one: fine for hedge legs, mechanism prototypes and
    plumbing tests, **not** admissible evidence for a cross-sectional stock-selection verdict.
    A US universe that actually contains its dead tickers needs a different vendor — CRSP, or an
    EODHD delisted-inclusive pull (**that key is dead as of 2026-07-31, qs-08h7 — do not plan
    around it without checking there first**). Tracked as qs-5kkj.
    """

    name = "npz_matrix"
    #: The *default* market, declared on the CLASS so ``supported_markets`` survives class-level
    #: introspection (qs-e1nu.21). It used to be set only in ``__init__``, which meant any "which
    #: adapters serve us.stock" scan over :class:`DataSource` subclasses found an empty tuple here
    #: and would have had to construct an instance — needing a root path it has no way to know.
    #: An instance built for another dir still overrides it below; one instance, one market dir.
    supported_markets: tuple[str, ...] = ("us.stock",)

    def __init__(self, root: str | Path, *, market_full: str = "us.stock") -> None:
        self.root = Path(root)
        self.supported_markets = (market_full,)

    @cached_property
    def _dates(self) -> pd.DatetimeIndex:
        return pd.to_datetime(
            pd.Index(np.load(self.root / "timestamps.npy", allow_pickle=True)), utc=True
        )

    @cached_property
    def _tickers(self) -> list[str]:
        return [x.strip() for x in (self.root / "pairs.txt").read_text().splitlines() if x.strip()]

    def available_tickers(self) -> list[str]:
        """Every ticker in this market's ``pairs.txt`` (matrix row order)."""
        return list(self._tickers)

    def _matrix(self, field: str) -> np.ndarray | None:
        fp = self.root / f"{field}.npz"
        if not fp.exists():
            return None
        return np.asarray(np.load(fp, allow_pickle=True)["data"])

    def _row(self, field: str, i: int) -> np.ndarray | None:
        mat = self._matrix(field)
        return None if mat is None else mat[i].astype(float)

    def _price_matrix(self) -> np.ndarray | None:
        """Adjusted close, falling back to raw close (the FX dir ships only ``close.npz``)."""
        m = self._matrix("adjusted_close")
        return m if m is not None else self._matrix("close")

    def _price_row(self, i: int) -> np.ndarray | None:
        r = self._row("adjusted_close", i)
        return r if r is not None else self._row("close", i)

    def _select(
        self, top_n: int | None, min_days: int, tickers: list[str] | None
    ) -> tuple[np.ndarray, np.ndarray, pd.DatetimeIndex]:
        """Liquidity/history selection in numpy (shared by close_panel + ohlcv_panels).

        Returns (kept row indices, all codes, dates) — a raw market can be 51 687 x 16 778,
        so the keep-set is decided *before* any DataFrame is built."""
        close = self._price_matrix()
        if close is None:
            return np.array([], dtype=int), np.array([]), pd.DatetimeIndex([])
        close = close.astype(float)
        codes = np.array(self._tickers)[: close.shape[0]]
        n_d = min(close.shape[1], len(self._dates))
        close, dates = close[: len(codes), :n_d], self._dates[:n_d]
        vol = self._matrix("volume")
        with np.errstate(invalid="ignore"):
            valid = np.isfinite(close) & (close > 0)
            obs = valid.sum(axis=1)
            base = np.where(valid, close, np.nan)
            dv = (
                np.nanmedian(base * vol.astype(float)[: len(codes), :n_d], axis=1)
                if vol is not None
                else np.nanmedian(base, axis=1)
            )
        dv = np.where(obs >= min_days, dv, -np.inf)
        if tickers is not None:
            dv = np.where(np.isin(codes, list(tickers)), dv, -np.inf)
        order = np.argsort(dv)[::-1]
        if top_n is not None:
            order = order[:top_n]
        return order[np.isfinite(dv[order])], codes, dates

    def _window(
        self, panel: pd.DataFrame, start: datetime | None, end: datetime | None
    ) -> pd.DataFrame:
        if start is not None:
            panel = panel[panel.index >= pd.Timestamp(start)]
        if end is not None:
            panel = panel[panel.index <= pd.Timestamp(end)]
        return panel

    def close_panel(
        self,
        *,
        top_n: int | None = None,
        min_days: int = 1,
        tickers: list[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """Cleaned ``(dates x tickers)`` adjusted-close panel — **survivor-biased**, see below.

        Keep tickers with >= ``min_days`` valid obs, then the ``top_n`` most liquid by median
        dollar volume (or an explicit ``tickers`` whitelist). NaN cells outside a name's quoted
        history are preserved, not filled — but that is a *fill* property, not a *coverage* one:
        the columns are the vendor's currently-listed ticker snapshot back-filled through
        history, so names that died are simply absent (see the class docstring).
        """
        keep, codes, dates = self._select(top_n, min_days, tickers)
        if len(keep) == 0:
            return pd.DataFrame()
        close = self._price_matrix().astype(float)[keep, : len(dates)]  # type: ignore[union-attr]
        panel = pd.DataFrame(close.T, index=dates, columns=codes[keep])
        panel = panel.where(np.isfinite(panel) & (panel > 0))
        panel = self._window(panel, start, end)
        return panel.dropna(how="all", axis=1).dropna(how="all", axis=0).sort_index()

    def ohlcv_panels(
        self,
        *,
        top_n: int | None = None,
        min_days: int = 1,
        tickers: list[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> dict[str, pd.DataFrame]:
        """Aligned ``{open,high,low,close,volume,vwap}`` wide panels for one liquidity-selected
        universe — the OHLCV bundle a formulaic-alpha zoo (Alpha101/GTJA191) consumes. All panels
        share the same (dates x tickers) grid so ``correlation(open, close)`` aligns. ``close``
        is adjusted; ``vwap`` falls back to typical price (H+L+C)/3 (the npz markets ship no
        turnover). NaN cells are kept, not filled.

        The universe carries the same severe survivor bias as :meth:`close_panel` — read the
        class docstring before using this for any cross-sectional verdict."""
        keep, codes, dates = self._select(top_n, min_days, tickers)
        out: dict[str, pd.DataFrame] = {}
        if len(keep) == 0:
            return out
        cols = codes[keep]
        sources = {"open": "open", "high": "high", "low": "low", "volume": "volume"}
        close_mat = self._price_matrix()
        panels: dict[str, np.ndarray] = {}
        if close_mat is not None:
            panels["close"] = close_mat.astype(float)[keep, : len(dates)]
        for name, field in sources.items():
            mat = self._matrix(field)
            if mat is not None:
                panels[name] = mat.astype(float)[keep, : len(dates)]
        for name, sub in panels.items():
            panel = pd.DataFrame(sub.T, index=dates, columns=cols)
            if name != "volume":
                panel = panel.where(np.isfinite(panel) & (panel > 0))
            out[name] = self._window(panel, start, end).sort_index()
        if {"high", "low", "close"} <= out.keys():
            out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
        return out

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"NpzMatrixSource is daily-only; got timeframe={timeframe!r}")
        # One instance serves one market dir, so a symbol from another market is a routing bug —
        # and an unguarded lookup cannot tell it apart from a ticker absent from pairs.txt. That
        # matters more here than elsewhere: the same matrices back us/fx/crypto dirs, so mixing
        # up which instance to ask is an easy mistake to make and a silent one (qs-e1nu.21).
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full} ({symbol})")
        try:
            i = self._tickers.index(symbol.code)
        except ValueError:
            return empty_bars()

        close = self._price_row(i)
        if close is None:
            return empty_bars()
        n = min(len(close), len(self._dates))
        close = close[:n]
        dates = self._dates[:n]

        def field(name: str) -> np.ndarray:
            row = self._row(name, i)
            return close if row is None else row[:n]

        out = pd.DataFrame(
            {
                "ts": dates,
                "open": field("open"),
                "high": field("high"),
                "low": field("low"),
                "close": close,
                "volume": (lambda v: np.zeros(n) if v is None else v[:n])(self._row("volume", i)),
            }
        )
        # the matrix pads with NaN outside a name's quoted history; drop those (and non-positive
        # prices) so only the genuine trading history is returned. NB the pad is a fill rule, not
        # a coverage claim — dead tickers never enter the matrix at all (see class docstring).
        out = out.loc[np.isfinite(close) & (close > 0)].reset_index(drop=True)
        mask = (out["ts"] >= pd.Timestamp(start)) & (out["ts"] <= pd.Timestamp(end))
        # base.py's contract says "sorted ascending" and "one row per ts", and this adapter did
        # neither: it emitted the timestamps.npy axis in FILE order, one row per axis entry
        # verbatim (qs-e1nu.21). That was safe only because the fornax pipeline happens to write
        # the axis monotonic and unique — properties nothing in this repo checks, on a file this
        # repo does not produce. Sorting and deduping here removes the dependency entirely.
        return (
            out.loc[mask, _COLUMNS]
            .sort_values("ts", kind="stable")
            .drop_duplicates("ts", keep="last")
            .reset_index(drop=True)
        )
