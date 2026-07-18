"""OpenBB fundamentals — exploration only; never production PIT."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import pandas as pd

from quant.data.fundamentals.base import FundamentalSource, empty_records
from quant.data.openbb.to_fundamentals import assert_not_production_pit, to_fundamentals

FetchFn = Callable[..., pd.DataFrame]


class OpenBBFundamentalSource(FundamentalSource):
    """Fetch fundamentals via OpenBB. Defaults to non-PIT exploration records."""

    name = "openbb_fundamentals"

    def __init__(
        self,
        provider: str = "fmp",
        *,
        pit: bool = False,
        fetch_fn: FetchFn | None = None,
    ) -> None:
        assert_not_production_pit(pit=pit, has_filed_date=False)
        self.provider = provider
        self.pit = pit
        self._fetch_fn = fetch_fn

    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        _ = start, end
        if self._fetch_fn is None:
            raise NotImplementedError(
                "live OpenBB fundamental fetch is exploration-only in v1; "
                "inject fetch_fn for probes or use EdgarFundamentalSource for PIT"
            )
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            for concept in concepts:
                raw = self._fetch_fn(ticker=ticker, concept=concept, provider=self.provider)
                if raw is None or raw.empty:
                    continue
                frames.append(
                    to_fundamentals(
                        raw,
                        ticker=ticker,
                        concept=concept,
                        allow_missing_filed_date=True,
                    )
                )
        if not frames:
            return empty_records()
        return pd.concat(frames, ignore_index=True)
