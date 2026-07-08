"""quant.data.cn_ashare — the one place A-share cross-sectional research data is assembled.

A deep module: a single ``cn_panel(universe)`` call returns survivorship-free,
corporate-action-adjusted, lookahead-free cross-sectional inputs, so research stops
re-implementing — often inconsistently (some scripts used raw ``close.pct_change()``, which
double-counts ex-dividend gaps and poisons vol factors) — the PIT-universe / adjustment /
pubDate-alignment logic. Prices come through :class:`CNStockSource` (the single place that
adjusts via ``pre_close``); index membership, fundamentals and daily valuation come from the
jqdata reference parquet.

    from quant.data.cn_ashare import cn_panel
    p = cn_panel("hs300+zz500")          # on fornax, where ~/dataset/cn_stock lives
    p.close                              # date x code, adjusted, PIT-masked (non-members NaN)
    p.fundamental("inc_net_profit_year_on_year")   # PIT-aligned by pubDate, no lookahead
    p.valuation("turnover_ratio")        # daily valuation field, PIT-masked
"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.cn_stock_src import CNStockSource

_START = datetime(2005, 1, 1, tzinfo=UTC)
_END = datetime(2100, 1, 1, tzinfo=UTC)


def _root(root: str | Path | None) -> Path:
    return Path(root or os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))


def cn_fin_forecast(root: str | Path | None = None) -> pd.DataFrame:
    """Raw earnings-guidance events (业绩预告, jqdata STK_FIN_FORECAST) from the L0 zone.

    The data layer owns L0 access — upper layers (e.g. ``GuidanceProvider``) call this
    rather than opening ``~/dataset`` themselves (layer discipline). Vendor columns
    verbatim: ``code/pub_date/end_date/profit_ratio_min/max/type``; ``pub_date`` is the
    point-in-time anchor a surprise becomes visible on."""
    return pd.read_parquet(_root(root) / "finance_extra" / "fin_forecast.parquet")


def _concat_years(directory: Path) -> pd.DataFrame:
    """Read + concat all yearly parquet shards in a jqdata L0 subdir (mtss/billboard)."""
    fs = sorted(directory.glob("*.parquet"))
    return pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True) if fs else pd.DataFrame()


def cn_daily_available(root: str | Path | None = None) -> bool:
    """Whether this host carries the jqdata daily price zone (availability probe)."""
    return (_root(root) / "daily" / "price").is_dir()


def cn_daily_codes(root: str | Path | None = None) -> list[str]:
    """Instrument codes present in the jqdata daily price zone (exchange-suffixed stems)."""
    return sorted(p.stem for p in (_root(root) / "daily" / "price").glob("*.parquet"))


def cn_mtss(root: str | Path | None = None) -> pd.DataFrame:
    """Raw margin-trading & short-selling balances (两融, jqdata mtss) from L0.

    Vendor columns verbatim: ``date/sec_code/fin_value(融资余额)/sec_value(融券余额)/
    fin_buy_value/fin_refund_value/...``. Data layer owns L0 access (layer discipline)."""
    return _concat_years(_root(root) / "mtss")


def cn_billboard(root: str | Path | None = None) -> pd.DataFrame:
    """Raw dragon-tiger-list seat flows (龙虎榜, jqdata) from L0.

    Vendor columns verbatim: ``code/day/net_value(席位净买额)/buy_value/sell_value/...``."""
    return _concat_years(_root(root) / "billboard")


def _membership(
    root: Path, indices: list[str], index: pd.DatetimeIndex, codes: list[str]
) -> pd.DataFrame:
    """Daily index-membership mask (rebalances forward-filled) -> date x code bool, survivorship-free."""
    frames = []
    for idx in indices:
        c = pd.read_parquet(root / "index" / f"components_{idx}.parquet")
        c["date"] = pd.to_datetime(c["date"], utc=True)
        frames.append(c)
    comp = pd.concat(frames).drop_duplicates(["date", "code"])
    wide = (
        comp.assign(m=True)
        .pivot_table(index="date", columns="code", values="m", fill_value=False)
        .sort_index()
        .astype(bool)
    )
    return (
        wide.reindex(index, method="ffill")
        .reindex(columns=codes, fill_value=False)
        .fillna(False)
        .astype(bool)
    )


@dataclass(frozen=True)
class CnPanel:
    """Survivorship-free, corporate-action-adjusted, lookahead-free A-share research inputs.

    ``close`` and ``members`` share the same (date x code) index/columns; non-member cells in
    ``close`` are NaN (a strategy holds only true members and liquidates on index exit). The
    ``fundamental`` / ``valuation`` accessors return panels on that same grid, PIT-masked."""

    close: pd.DataFrame
    members: pd.DataFrame
    root: Path

    def valuation(self, field: str) -> pd.DataFrame:
        """A daily valuation field (e.g. ``turnover_ratio`` / ``pb_ratio`` / ``market_cap``), masked."""
        frames = [
            pd.read_parquet(p, columns=["code", "day", field])
            for p in sorted(glob.glob(str(self.root / "daily" / "valuation" / "*.parquet")))
        ]
        v = pd.concat(frames, ignore_index=True)
        v["day"] = pd.to_datetime(v["day"], utc=True)
        panel = v.pivot_table(
            index="day", columns="code", values=field, aggfunc="last"
        ).sort_index()
        aligned = panel.reindex(self.close.index).reindex(columns=self.close.columns)
        return aligned.where(self.members)

    def fundamental(self, field: str, *, statement: str = "indicator") -> pd.DataFrame:
        """A point-in-time fundamental field — known only from ``pubDate`` onward (no lookahead),
        forward-filled to daily and PIT-masked. ``statement`` in
        {indicator, income, balance, cash_flow}."""
        f = pd.read_parquet(
            self.root / "financials" / f"{statement}.parquet", columns=["code", "pubDate", field]
        )
        f = f.dropna(subset=["pubDate"])
        f["pubDate"] = pd.to_datetime(f["pubDate"], utc=True)
        f = f.sort_values("pubDate")
        panel = (
            f.pivot_table(index="pubDate", columns="code", values=field, aggfunc="last")
            .sort_index()
            .ffill()  # carry each code's last announcement forward FIRST — reindex(method=
            # "ffill") alone picks whole source ROWS (only the codes announcing on that
            # exact date survive), silently dropping every earlier announcement (~3% coverage)
        )
        aligned = panel.reindex(self.close.index, method="ffill").reindex(
            columns=self.close.columns
        )
        return aligned.where(self.members)


def cn_panel(
    universe: str = "hs300+zz500",
    *,
    root: str | Path | None = None,
    start: datetime = _START,
    end: datetime = _END,
) -> CnPanel:
    """Build the survivorship-free, adjusted, lookahead-free A-share panel for a universe.

    ``universe`` is ``+``-joined jqdata index codes — ``hs300``, ``zz500``, ``hs300+zz500``,
    ``zz1000``, ``sz50`` — and the member set is every name that was EVER in those indices
    (dropped/delisted names included, so the panel is survivorship-free). Prices are adjusted
    by :class:`CNStockSource` (pre_close); non-member cells are NaN'd by the PIT mask."""
    r = _root(root)
    indices = universe.split("+")
    codes = sorted(
        {
            str(c)
            for idx in indices
            for c in pd.read_parquet(r / "index" / f"components_{idx}.parquet")["code"]
        }
    )
    src = CNStockSource(root=str(r))
    cols: dict[str, pd.Series] = {}
    for code in codes:
        bars = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), start, end)
        if not bars.empty:
            cols[code] = bars.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    members = _membership(r, indices, close.index, list(close.columns))
    close = close.where(members).dropna(how="all", axis=1).dropna(how="all", axis=0)
    members = members.reindex(index=close.index, columns=close.columns)
    return CnPanel(close=close, members=members, root=r)


def cn_ohlcv_panels(
    universe: str = "hs300+zz500",
    *,
    root: str | Path | None = None,
    start: datetime = _START,
    end: datetime = _END,
) -> dict[str, pd.DataFrame]:
    """Aligned ``{open,high,low,close,volume,vwap}`` A-share panels for the formulaic-alpha zoo.

    Same survivorship-free, ``pre_close``-adjusted, PIT-masked universe as :func:`cn_panel`, but
    every OHLCV field (one fetch per code). ``vwap`` falls back to typical price (H+L+C)/3. All
    panels share the (date x code) grid so ``correlation(open, close)`` aligns — the CN substrate
    for Alpha101 / GTJA191 (the market these price-volume alphas were designed for)."""
    r = _root(root)
    indices = universe.split("+")
    codes = sorted(
        {
            str(c)
            for idx in indices
            for c in pd.read_parquet(r / "index" / f"components_{idx}.parquet")["code"]
        }
    )
    src = CNStockSource(root=str(r))
    fields = ["open", "high", "low", "close", "volume"]
    cols: dict[str, dict[str, pd.Series]] = {f: {} for f in fields}
    for code in codes:
        bars = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), start, end)
        if bars.empty:
            continue
        b = bars.set_index("ts")
        for f in fields:
            cols[f][code] = b[f]
    panels = {f: pd.DataFrame(cols[f]).sort_index() for f in fields}
    members = _membership(r, indices, panels["close"].index, list(panels["close"].columns))
    masked = panels["close"].where(members).dropna(how="all", axis=1).dropna(how="all", axis=0)
    out = {
        f: panels[f].where(members).reindex(index=masked.index, columns=masked.columns)
        for f in fields
    }
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out
