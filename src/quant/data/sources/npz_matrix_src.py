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
from quant.data.base import DataSource

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class NpzMatrixSource(DataSource):
    name = "npz_matrix"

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

    def close_panel(
        self,
        *,
        top_n: int | None = None,
        min_days: int = 1,
        tickers: list[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """Cleaned, survivorship-free ``(dates x tickers)`` adjusted-close panel.

        Selection happens in numpy *before* any DataFrame is built (a raw market can be
        51 687 x 16 778): keep tickers with >= ``min_days`` valid observations, then the
        ``top_n`` most liquid by median dollar volume (``close * volume``; falls back to
        median price when no volume matrix exists). Pass ``tickers`` to restrict to an
        explicit whitelist (e.g. the G10 FX crosses) instead of ranking by liquidity. NaN
        cells before listing / after delisting are preserved, not filled — the panel is
        survivorship-free by construction.
        """
        close = self._price_matrix()
        if close is None:
            return pd.DataFrame()
        close = close.astype(float)
        codes = np.array(self._tickers)[: close.shape[0]]
        dates = self._dates
        n_d = min(close.shape[1], len(dates))
        close, dates = close[: len(codes), :n_d], dates[:n_d]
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
        keep = order[np.isfinite(dv[order])]

        panel = pd.DataFrame(close[keep].T, index=dates, columns=codes[keep])
        panel = panel.where(np.isfinite(panel) & (panel > 0))
        if start is not None:
            panel = panel[panel.index >= pd.Timestamp(start)]
        if end is not None:
            panel = panel[panel.index <= pd.Timestamp(end)]
        return panel.dropna(how="all", axis=1).dropna(how="all", axis=0).sort_index()

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"NpzMatrixSource is daily-only; got timeframe={timeframe!r}")
        try:
            i = self._tickers.index(symbol.code)
        except ValueError:
            return pd.DataFrame(columns=_COLUMNS)

        close = self._price_row(i)
        if close is None:
            return pd.DataFrame(columns=_COLUMNS)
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
        # a survivorship-free matrix pads with NaN before listing / after delisting; drop those
        # (and non-positive prices) so only the genuine trading history is returned.
        out = out.loc[np.isfinite(close) & (close > 0)].reset_index(drop=True)
        mask = (out["ts"] >= pd.Timestamp(start)) & (out["ts"] <= pd.Timestamp(end))
        return out.loc[mask, _COLUMNS].reset_index(drop=True)
