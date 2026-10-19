"""Point-in-time S&P 500 membership — the antidote to survivorship bias.

A backtest that picks from *today's* index members and applies them to the past is
survivorship-biased: it never holds the names that later went bankrupt or got dropped
(Lehman, Washington Mutual, ...), so its "losers" leg is secretly all dip-and-recover
winners. This layer answers "who was actually in the S&P 500 on date X" from a
point-in-time constituents file, so a strategy can hold the *real* historical universe
and liquidate a name on the day it leaves the index.

Constituents file (`market_data/reference/sp500_constituents.csv`): columns
``ticker, start_date, end_date`` — ``end_date`` empty means still a member; a ticker may
appear in multiple rows (re-entries). Sourced from fja05680/sp500.

Price data for ~1200 historical members is large (hundreds of MB) so it is NOT committed;
``sp500_close_panel`` fetches on demand via ``load_bars`` into the local cache (the bulk
archive belongs in R2 — see research/BACKLOG.md). Names whose ticker Yahoo has purged
(true bankruptcies like LEH) come back empty and are reported as ``missing``; handle their
index exit with a conservative mark, since the de-biasing comes from holding them while
they were members, not from a clean post-exit price."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars

_DEFAULT_PATH = PROJECT_ROOT / "market_data" / "reference" / "sp500_constituents.csv"


def _to_ts(d: datetime | str | pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(d)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _yahoo_code(ticker: str) -> str:
    """S&P tickers use '.' for share classes (BRK.B); Yahoo uses '-' (BRK-B)."""
    return ticker.replace(".", "-")


class SP500Universe:
    def __init__(self, path: Path | str | None = None) -> None:
        # keep_default_na=False: pandas' NA tokens (NA, NAN, NULL, ...) are real tickers and
        # would otherwise become NaN, breaking every sorted()/set() over the universe (qs-m85d)
        df = pd.read_csv(
            Path(path) if path else _DEFAULT_PATH, dtype={"ticker": str}, keep_default_na=False
        )
        df["start_date"] = pd.to_datetime(df["start_date"], utc=True)
        df["end_date"] = pd.to_datetime(df["end_date"].replace("", None), utc=True)  # NaT = member
        self._df = df

    def members_on(self, d: datetime | str | pd.Timestamp) -> set[str]:
        """Tickers that were S&P 500 members on date ``d``."""
        ts = _to_ts(d)
        m = self._df
        mask = (m["start_date"] <= ts) & (m["end_date"].isna() | (m["end_date"] >= ts))
        return set(m.loc[mask, "ticker"])

    def tickers_in_range(
        self, start: datetime | str | pd.Timestamp, end: datetime | str | pd.Timestamp
    ) -> list[str]:
        """Every ticker that was a member at any point in [start, end]."""
        s, e = _to_ts(start), _to_ts(end)
        m = self._df
        mask = (m["start_date"] <= e) & (m["end_date"].isna() | (m["end_date"] >= s))
        return sorted(set(m.loc[mask, "ticker"]))

    def membership_matrix(self, dates: pd.DatetimeIndex) -> pd.DataFrame:
        """Boolean (dates x ticker) frame: True where the ticker was a member that day."""
        tickers = self.tickers_in_range(dates.min(), dates.max())
        end_cap = dates.max()
        out = pd.DataFrame(False, index=dates, columns=tickers)
        for ticker, grp in self._df[self._df["ticker"].isin(tickers)].groupby("ticker"):
            col = pd.Series(False, index=dates)
            for _, row in grp.iterrows():
                end = row["end_date"] if pd.notna(row["end_date"]) else end_cap
                col |= (dates >= row["start_date"]) & (dates <= end)
            out[ticker] = col.to_numpy()
        return out


class BroadUSUniverse(SP500Universe):
    """A liquidity-screened BROAD US universe (small-caps included, survivorship-free).

    The antidote to the large-cap-only graveyard: SP500 / the committed baseline are ~500-800
    large caps, so the illiquidity / size premia that live in small caps are simply absent — a
    price-volume factor screen on them reads as a graveyard even when the effect is real and
    large in the broad tape (dollar-volume/amihud lit up at Sharpe ~2 on the 2400-name broad
    universe, invisible on SP500). Same ``(ticker, start_date, end_date)`` membership mechanics
    as :class:`SP500Universe`, but membership = each name's TRADING period (first→last bar in
    the EODHD lake) over a set filtered by trailing liquidity — so it flows through the exact
    ``us_ohlcv_panels`` gate (RawSource adjusted + ``clean_panel`` + audit), NOT a hand-built
    raw read. Built by :func:`build_broad_us_universe`; the artifact is not committed (fornax
    lake-derived). Membership-by-trading-period carries a mild ever-liquid selection bias; a
    PIT trailing-liquidity mask is the documented refinement (see qs-kuuy follow-up)."""


def build_broad_us_universe(
    *,
    lake_dir: Path | str,
    out_path: Path | str,
    min_dollar_vol: float = 2e6,
    min_price: float = 3.0,
    min_rows: int = 750,
    top_n: int = 2500,
) -> pd.DataFrame:
    """Scan the EODHD ``eod/US`` lake, keep liquid common stocks, write the broad-universe
    membership CSV (``ticker, start_date, end_date`` = each name's first→last traded bar).

    Universe construction legitimately reads the raw lake (like SP500's constituents file) —
    it is the PANEL that must flow through the gate, which :class:`BroadUSUniverse` +
    ``us_ohlcv_panels`` then does. Run on fornax where the lake lives."""
    import os
    import re

    import numpy as np

    common = re.compile(r"^[A-Z]{1,5}\.parquet$")  # common-stock ticker; excludes 0P.../funds
    ld = Path(lake_dir)
    rows: list[dict[str, object]] = []
    for fn in os.listdir(ld):
        if not common.match(fn):
            continue
        try:
            d = pd.read_parquet(ld / fn, columns=["date", "close", "volume"])
        except Exception:
            continue
        if len(d) < min_rows:
            continue
        recent = d.tail(252)
        dv = float((recent["close"] * recent["volume"]).median())
        if (
            float(recent["close"].iloc[-1]) < min_price
            or not np.isfinite(dv)
            or dv < min_dollar_vol
        ):
            continue
        dates = pd.to_datetime(d["date"])
        rows.append(
            {"ticker": fn[:-8], "start_date": dates.min(), "end_date": dates.max(), "_dv": dv}
        )
    df = pd.DataFrame(rows).sort_values("_dv", ascending=False).head(top_n)
    out = df[["ticker", "start_date", "end_date"]].reset_index(drop=True)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(out_path, index=False)
    return out


def sp500_close_panel(
    start: datetime | str | pd.Timestamp,
    end: datetime | str | pd.Timestamp,
    *,
    store: object | None = None,
    source: object | None = None,
    universe: SP500Universe | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Build a point-in-time-masked close panel over the S&P 500.

    Loads each ticker that was ever a member in [start, end] via ``load_bars`` (cache-first),
    then NaNs out every cell on a day the ticker was not in the index — so a strategy that
    reads this panel automatically holds only true members and liquidates on exit.

    Returns ``(close, membership, missing)``: the masked close panel, the boolean membership
    matrix, and the tickers with no available price data (purged bankruptcies)."""
    universe = universe or SP500Universe()
    s, e = _to_ts(start), _to_ts(end)
    tickers = universe.tickers_in_range(s, e)

    series: dict[str, pd.Series] = {}
    missing: list[str] = []
    for ticker in tickers:
        sym = Symbol(market="us", kind="stock", code=_yahoo_code(ticker))
        df = load_bars(sym, s, e, store=store, source=source)  # type: ignore[arg-type]
        if df.empty:
            missing.append(ticker)
            continue
        series[ticker] = df.set_index("ts")["close"]

    if not series:
        empty = pd.DataFrame()
        return empty, empty, missing

    close = pd.concat(series, axis=1).sort_index()
    membership = universe.membership_matrix(close.index).reindex(
        columns=close.columns, fill_value=False
    )
    return close.where(membership), membership, missing
