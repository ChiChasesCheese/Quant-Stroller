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
from quant.data.base import DataSource
from quant.data.cn_splice import splice_guidance
from quant.data.sources.akshare_cn_src import AksharedCNSource
from quant.data.sources.cn_stock_src import CNStockSource
from quant.data.sources.spliced_cn_src import SplicedCnSource

_START = datetime(2005, 1, 1, tzinfo=UTC)
_END = datetime(2100, 1, 1, tzinfo=UTC)

# liquid probes for the jqdata freeze date (unlikely all halted on the same day)
_FREEZE_PROBES = ("000001", "600000", "600519", "000002", "601398")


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


# --- the spliced CN seam (jqdata history + AkShare increment), for the thawed paper track -----


def cn_jqdata_freeze(root: str | Path | None = None) -> pd.Timestamp:
    """The jqdata archive's frozen last bar date (max over a few liquid probes).

    The archive is frozen uniformly, but any single probe may be halted on the final day, so we
    take the max over several liquid names. This is the boundary the AkShare increment extends past.
    """
    src = CNStockSource(root=str(_root(root)))
    dates = []
    for code in _FREEZE_PROBES:
        bars = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), _START, _END)
        if not bars.empty:
            dates.append(bars["ts"].max())
    if not dates:
        raise ValueError("no jqdata price data found for any freeze probe")
    return max(dates)


def cn_spliced_close_panel(
    universe: str = "hs300+zz500",
    *,
    root: str | Path | None = None,
    start: datetime = _START,
    end: datetime = _END,
    source: DataSource | None = None,
    limit: int | None = None,
) -> pd.DataFrame:
    """Survivorship-free, PIT-masked (date x code) adjusted-close panel over the SPLICED CN seam.

    Identical universe/masking to :func:`cn_panel` but prices come from :class:`SplicedCnSource`
    (jqdata history seam-clean with the AkShare increment), so the panel's dates run past the
    jqdata freeze — the entry the thawed paper track reads. Consumers never see the two vendors.
    ``limit`` caps the code count *before* fetching (a quick run that spares the AkShare endpoint).
    """
    r = _root(root)
    indices = universe.split("+")
    codes = sorted(
        {
            str(c)
            for idx in indices
            for c in pd.read_parquet(r / "index" / f"components_{idx}.parquet")["code"]
        }
    )
    if limit:
        codes = codes[:limit]
    src = source or SplicedCnSource(root=str(r))
    cols: dict[str, pd.Series] = {}
    for code in codes:
        bars = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), start, end)
        if not bars.empty:
            cols[code] = bars.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    members = _membership(r, indices, close.index, list(close.columns))
    close = close.where(members).dropna(how="all", axis=1).dropna(how="all", axis=0)
    return close


def _recent_report_periods(freeze: pd.Timestamp, n: int = 3) -> list[str]:
    """The last ``n`` fiscal quarter-ends up to ``freeze`` (YYYYMMDD), the periods AkShare guidance
    is queried by. Guidance for these periods keeps arriving after the price freeze."""
    q_ends = pd.date_range(end=pd.Timestamp(freeze).tz_localize(None), freq="QE", periods=n + 1)
    return [d.strftime("%Y%m%d") for d in q_ends[-n:]]


def cn_spliced_guidance(
    *,
    root: str | Path | None = None,
    freeze: pd.Timestamp | None = None,
    periods: list[str] | None = None,
    source: AksharedCNSource | None = None,
) -> pd.DataFrame:
    """jqdata ``fin_forecast`` (<=freeze) spliced with the AkShare guidance increment (>freeze).

    The event-stream analogue of :func:`cn_spliced_close_panel`: jqdata is authoritative through the
    freeze, only AkShare rows announced after it are appended (de-duped on code/end_date/pub_date).
    ``pub_date`` is the PIT anchor. Consumers read one guidance frame, not two vendors.
    """
    r = _root(root)
    if freeze is None:
        freeze = cn_jqdata_freeze(r)
    jq_ff = cn_fin_forecast(root=r)
    ak = source or AksharedCNSource()
    inc = ak.fetch_guidance(periods or _recent_report_periods(freeze))
    return splice_guidance(jq_ff, inc, freeze=pd.Timestamp(freeze))


# --- universe hygiene: PIT 申万行业 + is_st (qs-pkp) -----------------------------------------


def cn_industry_pit_long(root: str | Path | None = None) -> pd.DataFrame:
    """Raw PIT industry membership (jqdata ``industry_pit/industry_pit.parquet``).

    Columns include ``date``, ``code``, ``sw_l1`` (申万一级) and deeper levels. Each row is the
    industry assignment *as of* ``date`` — do not backfill today's map onto history.
    """
    path = _root(root) / "industry_pit" / "industry_pit.parquet"
    if not path.is_file():
        return pd.DataFrame(columns=["date", "code", "sw_l1"])
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"], utc=True)
    return df


def cn_sw_l1_panel(
    index: pd.DatetimeIndex,
    columns: pd.Index | list[str],
    *,
    root: str | Path | None = None,
) -> pd.DataFrame:
    """Date x code 申万一级行业 panel, PIT-aligned (ffill within each code, never peek ahead)."""
    raw = cn_industry_pit_long(root)
    if raw.empty or "sw_l1" not in raw.columns:
        return pd.DataFrame(index=index, columns=columns, dtype=object)
    wide = (
        raw.dropna(subset=["sw_l1"])
        .drop_duplicates(["date", "code"], keep="last")
        .pivot(index="date", columns="code", values="sw_l1")
        .sort_index()
    )
    # per-code ffill after reindex to the research calendar — causal within each name
    return wide.reindex(index).ffill().reindex(columns=list(columns))


def sw_l1_sector_exposures(industry: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """One-hot ``sector_<sw_l1>`` exposure panels from a PIT industry code panel.

    Unlike :func:`quant.risk.exposures.sector_dummies` (static map), this is **date-varying** so
    industry changes mid-sample stay PIT-correct for :func:`quant.risk.neutralize_panel`.
    """
    out: dict[str, pd.DataFrame] = {}
    # dropna unique levels across the whole panel
    levels = sorted({str(v) for v in industry.to_numpy().ravel() if pd.notna(v)})
    for level in levels:
        out[f"sector_{level}"] = (industry == level).astype(float)
    return out


def cn_is_st_mask(
    index: pd.DatetimeIndex,
    columns: pd.Index | list[str],
    *,
    root: str | Path | None = None,
) -> pd.DataFrame:
    """Date x code bool mask: True where the name is ST/*ST on that date (PIT yearly shards)."""
    st_dir = _root(root) / "is_st"
    if not st_dir.is_dir():
        return pd.DataFrame(False, index=index, columns=list(columns))
    frames = [pd.read_parquet(p) for p in sorted(st_dir.glob("is_st_*.parquet"))]
    if not frames:
        return pd.DataFrame(False, index=index, columns=list(columns))
    raw = pd.concat(frames, ignore_index=True)
    # tolerate common jqdata schemas: date/code + is_st|st|flag
    date_col = next(c for c in ("date", "day", "trade_date") if c in raw.columns)
    code_col = next(c for c in ("code", "sec_code") if c in raw.columns)
    flag_col = next((c for c in ("is_st", "st", "flag") if c in raw.columns), None)
    raw[date_col] = pd.to_datetime(raw[date_col], utc=True)
    if flag_col is None:
        # presence-only shard: every row means ST that day
        raw["_st"] = True
        flag_col = "_st"
    else:
        raw[flag_col] = raw[flag_col].astype(bool)
    wide = (
        raw.loc[raw[flag_col]]
        .drop_duplicates([date_col, code_col], keep="last")
        .assign(_v=True)
        .pivot(index=date_col, columns=code_col, values="_v")
        .sort_index()
    )
    filled = wide.reindex(index).reindex(columns=list(columns)).fillna(False)
    return filled.astype(bool)


def apply_st_filter(panel: pd.DataFrame, is_st: pd.DataFrame) -> pd.DataFrame:
    """Universe hygiene: NaN out ST/*ST names (weights/signals must not hold them)."""
    mask = is_st.reindex(index=panel.index, columns=panel.columns).fillna(False)
    return panel.where(~mask)
