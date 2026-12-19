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
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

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


def cn_root(root: str | Path | None = None) -> Path:
    """The jqdata A-share archive root — ``CN_DATASET`` if set, else ``~/dataset/cn_stock``.

    The **one** place that env key is read. Research code that needs the CN zone calls the
    accessors below; when it genuinely needs the directory (an availability message, a
    sibling archive) it calls this rather than re-deriving the path, so the layer-discipline
    gate has a single honest entry instead of sixteen hand-rolled ones (qs-e1nu.7).

    A leading ``~`` is expanded: the deploy commands pass ``CN_DATASET=~/dataset/cn_stock`` and a
    shell that does not expand it (``ssh host 'python ...'`` quoting, a systemd unit) would
    otherwise hand us a literal ``~`` directory that silently does not exist. podK already did
    this expansion by hand; doing it here keeps every caller on the same rule.
    """
    raw = root or os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock"))
    return Path(os.path.expanduser(str(raw)))


def cn_archive_root(root: str | Path | None = None) -> Path:
    """The fornax archive root that holds ``cn_stock/`` next to ``cn_options/`` / ``cn_futures/``.

    ``FORNAX_DATASET`` if set, else ``~/dataset``. Same role as :func:`cn_root` one level up:
    the CN option / futures pods need the sibling zones, and this is where that env key is read.
    """
    return Path(
        os.path.expanduser(str(root or os.environ.get("FORNAX_DATASET", Path.home() / "dataset")))
    )


# --- reference axes: one table instead of sixteen hand-rolled path expressions ----------------
#
# ``(subdir, shard pattern)``. A pattern with a ``*`` is year-sharded (concat in name order); a
# bare filename is a single parquet. Adding an axis = one row here, never a path in research/.
_AXES: dict[str, tuple[str, str]] = {
    "mtss": ("mtss", "mtss_*.parquet"),  # margin-trading & short-selling balances
    "billboard": ("billboard", "billboard_*.parquet"),  # dragon-tiger list seat flows
    "locked_shares": ("locked_shares", "locked_*.parquet"),  # restricted-share unlock schedule
    "call_auction": ("call_auction", "call_auction_*.parquet"),  # call-auction snapshots
    "margin": ("margin", "margin_universe.parquet"),  # marginable universe
    "holder_num": ("finance_extra", "holder_num.parquet"),  # shareholder count
    "fin_forecast": ("finance_extra", "fin_forecast.parquet"),  # earnings guidance
    "industry_pit": ("industry_pit", "industry_pit.parquet"),  # PIT Shenwan industry
    "is_st": ("is_st", "is_st_*.parquet"),  # ST flags
    "valuation": ("daily/valuation", "*.parquet"),  # daily pb/pe/turnover/market_cap
    "fin_indicator": ("financials", "indicator.parquet"),  # pubDate-anchored fundamentals
    "fin_income": (
        "financials",
        "income.parquet",
    ),  # income statement (year-to-date cumulative; convert to single-quarter)
    "fin_balance": ("financials", "balance.parquet"),  # balance sheet (point-in-time values)
    "fin_cashflow": (
        "financials",
        "cash_flow.parquet",
    ),  # cash-flow statement (cumulative; convert to single-quarter)
}

AxisName = Literal[
    "mtss",
    "billboard",
    "locked_shares",
    "call_auction",
    "margin",
    "holder_num",
    "fin_forecast",
    "industry_pit",
    "is_st",
    "valuation",
    "fin_indicator",
    "fin_income",
    "fin_balance",
    "fin_cashflow",
]


def _axis_shard_paths(
    name: AxisName, root: str | Path | None, years: Iterable[int] | None
) -> list[Path]:
    subdir, pattern = _AXES[name]
    base = cn_root(root) / subdir
    if "*" not in pattern:
        fp = base / pattern
        return [fp] if fp.is_file() else []
    shards = sorted(base.glob(pattern))
    if years is None:
        return shards
    wanted = {int(y) for y in years}
    keep = []
    for fp in shards:
        try:
            year = int(fp.stem.rsplit("_", 1)[-1])
        except ValueError:
            continue  # a shard whose stem carries no year cannot answer a year filter
        if year in wanted:
            keep.append(fp)
    return keep


def cn_axis_available(name: AxisName, root: str | Path | None = None) -> bool:
    """Whether this host carries the named jqdata reference axis (availability probe)."""
    return bool(_axis_shard_paths(name, root, None))


def cn_axis_shards(
    name: AxisName,
    *,
    root: str | Path | None = None,
    columns: Sequence[str] | None = None,
    years: Iterable[int] | None = None,
) -> Iterator[pd.DataFrame]:
    """Yield one vendor-verbatim frame per shard of a jqdata reference axis, in name order.

    The streaming form of :func:`cn_axis`: ``call_auction`` is ~7M rows across eleven yearly
    shards, so its consumer prunes columns (``columns=``) and never materializes the whole
    archive at once. Rows and column order are the vendor's — this is the raw zone's own shape.
    """
    for fp in _axis_shard_paths(name, root, years):
        yield pd.read_parquet(fp, columns=list(columns) if columns is not None else None)


def cn_axis(
    name: AxisName,
    *,
    root: str | Path | None = None,
    columns: Sequence[str] | None = None,
    years: Iterable[int] | None = None,
) -> pd.DataFrame:
    """One jqdata reference axis as a single long frame, vendor columns verbatim.

    Concatenates the axis' shards in name order (``ignore_index``); returns an empty frame when
    the host carries no shard. ``years`` restricts year-sharded axes; ``columns`` prunes at the
    parquet level. Callers get data, not a path — the raw zone stays the data layer's business.
    """
    frames = list(cn_axis_shards(name, root=root, columns=columns, years=years))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def cn_shortable_panel(
    index: pd.DatetimeIndex,
    codes: Sequence[str],
    *,
    root: str | Path | None = None,
) -> pd.DataFrame:
    """Point-in-time (date x code) mask of names that were BORROWABLE, for the borrow gate.

    Built from the ``margin`` axis (jqdata ``margin_universe``), keeping ``kind == 'sec'`` —
    the securities-lending eligible list, i.e. what may be sold short. ``kind == 'cash'`` is the margin-buy
    list and is a different permission; conflating them would grant a locate that never existed.

    The list is published as of-dates, so entries are forward-filled to daily and any bar
    before a name's first appearance is False: a stock that became borrowable in 2023 was not
    borrowable in 2018, and treating it otherwise is the same lookahead as a terminal-survivor
    universe. Codes the venue never listed come back all-False rather than missing, so the
    consumer sees "not borrowable" instead of "no data" — see
    :func:`quant.experiment.gates.borrow_availability_gate`, which fails closed on both.

    Returns an all-False panel when the host carries no margin axis (off-fornax), which the
    gate reads as an unborrowable short leg — the conservative direction."""
    idx = pd.DatetimeIndex(index)
    cols = list(codes)
    empty = pd.DataFrame(False, index=idx, columns=cols, dtype=bool)
    raw = cn_axis("margin", root=root, columns=["date", "code", "kind"])
    if raw.empty:
        return empty
    sec = raw.loc[raw["kind"].astype("string") == "sec", ["date", "code"]].copy()
    if sec.empty:
        return empty
    sec["date"] = pd.to_datetime(sec["date"])
    if idx.tz is not None:
        sec["date"] = sec["date"].dt.tz_localize(idx.tz)
    sec = sec.loc[sec["code"].isin(cols)]
    if sec.empty:
        return empty
    listed = (
        sec.assign(on=True)
        .drop_duplicates(["date", "code"])
        .pivot(index="date", columns="code", values="on")
        .astype("boolean")
    )
    # union the publication dates with the requested bars, ffill, then trim back: a bar between
    # two publications inherits the most recent list, and bars before the first stay False.
    merged = listed.reindex(listed.index.union(idx)).ffill()
    # Stay on the nullable BooleanDtype through the fill: reindexing widens to object, and
    # .fillna on an object frame is on a pandas 2.x deprecation path. Bars before a name's
    # first publication are pd.NA here and become False — never borrowable, never NaN.
    out = merged.reindex(index=idx, columns=cols).astype("boolean").fillna(False)
    return out.astype(bool)


def cn_fin_forecast(root: str | Path | None = None) -> pd.DataFrame:
    """Raw earnings-guidance events (earnings guidance, jqdata STK_FIN_FORECAST) from the L0 zone.

    The data layer owns L0 access — upper layers (e.g. ``GuidanceProvider``) call this
    rather than opening ``~/dataset`` themselves (layer discipline). Vendor columns
    verbatim: ``code/pub_date/end_date/profit_ratio_min/max/type``; ``pub_date`` is the
    point-in-time anchor a surprise becomes visible on."""
    return cn_axis("fin_forecast", root=root)


def cn_daily_available(root: str | Path | None = None) -> bool:
    """Whether this host carries the jqdata daily price zone (availability probe)."""
    return (cn_root(root) / "daily" / "price").is_dir()


def cn_daily_codes(root: str | Path | None = None) -> list[str]:
    """Instrument codes present in the jqdata daily price zone (exchange-suffixed stems)."""
    return sorted(p.stem for p in (cn_root(root) / "daily" / "price").glob("*.parquet"))


def cn_mtss(root: str | Path | None = None) -> pd.DataFrame:
    """Raw margin-trading & short-selling balances (jqdata mtss) from L0.

    Vendor columns verbatim: ``date/sec_code/fin_value(margin-buy balance)/sec_value(short-sell balance)/
    fin_buy_value/fin_refund_value/...``. Data layer owns L0 access (layer discipline)."""
    return cn_axis("mtss", root=root)


def cn_billboard(root: str | Path | None = None) -> pd.DataFrame:
    """Raw dragon-tiger-list seat flows (jqdata) from L0.

    Vendor columns verbatim: ``code/day/net_value(seat net buy)/buy_value/sell_value/...``."""
    return cn_axis("billboard", root=root)


# --- price zone + PIT universe: the panels research actually asks for -------------------------


def cn_index_components(
    indices: str | Iterable[str], *, root: str | Path | None = None
) -> pd.DataFrame:
    """Long-format PIT index constituents ``[date (UTC), code]``, de-duplicated across ``indices``.

    One row per (rebalance snapshot, member). Survivorship-free by construction: a name that was
    dropped from the index is still in the history, so the universe built from this frame is the
    one that existed at the time, never today's list backfilled. Missing component files are
    skipped (an off-fornax host simply gets an empty frame).
    """
    names = [indices] if isinstance(indices, str) else list(indices)
    base = cn_root(root) / "index"
    frames = [
        pd.read_parquet(fp, columns=["date", "code"])
        for fp in (base / f"components_{n}.parquet" for n in names)
        if fp.is_file()
    ]
    if not frames:
        return pd.DataFrame(columns=["date", "code"])
    comp = pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return comp


def cn_pit_universe(
    indices: str | Iterable[str], *, root: str | Path | None = None
) -> pd.DataFrame:
    """PIT membership mask on the rebalance grid: ``date x code`` bool, union over ``indices``.

    ``True`` where the code was a member as of that snapshot. The grid is the snapshot dates, not
    a trading calendar — consumers put it on their price index with
    ``.reindex(close.index, method="ffill")``, which is what makes membership strictly causal
    (day ``t`` is decided by the last snapshot at or before ``t``). Empty frame off-fornax.
    """
    comp = cn_index_components(indices, root=root)
    if comp.empty:
        return pd.DataFrame()
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def cn_index_close(code: str, *, root: str | Path | None = None) -> pd.Series:
    """Daily close level of a jqdata index (``index_daily/<code>.parquet``), UTC-indexed, sorted.

    Index levels are already unadjusted totals — no ``factor`` applies. Empty series when this
    host does not carry the index (the pods' "run on fornax" branch).

    A non-numeric ``close`` **raises** rather than becoming NaN. This is podH's original rule and
    the deliberate one: an index level is the denominator of a beta, and a silently NaN'd level
    propagates into a hedge ratio instead of stopping the run. podK's replaced loader coerced
    (``pd.to_numeric(errors="coerce")``), so this is a behaviour change for podK on dirty input —
    pinned by ``test_index_close_raises_on_a_non_numeric_close`` and measured on the real archive
    (``n_non_numeric``) in ``research/logs/qs_e1nu7_fornax_equivalence.json`` (qs-e1nu.7).
    """
    fp = cn_root(root) / "index_daily" / f"{code}.parquet"
    if not fp.is_file():
        return pd.Series(dtype=float)
    df = pd.read_parquet(fp, columns=["date", "close"])
    ts = pd.to_datetime(df["date"], utc=True)
    return pd.Series(df["close"].to_numpy(dtype=float), index=ts).sort_index()


def cn_index_ohlc(code: str, *, root: str | Path | None = None) -> pd.DataFrame:
    """Daily ``open/high/low/close`` of a jqdata index, UTC ``ts`` sorted; untraded rows dropped.

    The OHLC sibling of :func:`cn_index_close` for session decompositions (overnight =
    open / prior close, intraday = close / open). Index levels need no adjustment. Empty frame
    when this host does not carry the index."""
    cols = ["ts", "open", "high", "low", "close"]
    fp = cn_root(root) / "index_daily" / f"{code}.parquet"
    if not fp.is_file():
        return pd.DataFrame({c: pd.Series(dtype=float) for c in cols})
    df = pd.read_parquet(fp, columns=["date", "open", "high", "low", "close"])
    df = df[df["close"].notna() & df["open"].notna()]
    out = pd.DataFrame({"ts": pd.to_datetime(df["date"], utc=True)})
    for c in cols[1:]:
        out[c] = pd.to_numeric(df[c], errors="raise").to_numpy(dtype=float)
    return out.sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)


def cn_iter_price_frames(
    codes: Iterable[str],
    *,
    root: str | Path | None = None,
    columns: Sequence[str] | None = None,
) -> Iterator[tuple[str, pd.DataFrame]]:
    """Stream ``(code, vendor frame)`` from the jqdata daily price zone — one file live at a time.

    The default way to walk the price zone with vendor columns this module does not shape
    (``high_limit`` / ``low_limit`` / ``pre_close`` / ``avg``) or a bespoke row filter: a caller
    that reduces each frame as it arrives (a column, a median, a mask) never holds more than one.
    A 2000-name CN cross-section is ~1GB of vendor columns and the pods run on a **borrowed** host,
    so ``for code, df in cn_iter_price_frames(codes)`` is the shape to reach for; the eager
    :func:`cn_price_frames` is for the callers that genuinely need every frame side by side.

    Codes with no parquet on this host are silently skipped, so an off-fornax caller iterates zero
    times rather than raising. Rows and column order are the vendor's.
    """
    price_dir = cn_root(root) / "daily" / "price"
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if fp.is_file():
            yield str(code), pd.read_parquet(fp, columns=list(columns) if columns else None)


def cn_price_frames(
    codes: Iterable[str],
    *,
    root: str | Path | None = None,
    columns: Sequence[str] | None = None,
) -> dict[str, pd.DataFrame]:
    """Every per-code jqdata daily price frame at once, vendor columns verbatim, keyed by code.

    :func:`cn_iter_price_frames` materialized. Only for consumers that need the frames **side by
    side** (podJ builds seven aligned panels from one dict); everything else should stream, because
    this is where the ~1GB goes. Prefer :func:`cn_price_panels` / :func:`cn_adjusted_close` when
    the shaping is the ordinary one — this returns the raw zone's own shape and the caller owns it.
    """
    return dict(cn_iter_price_frames(codes, root=root, columns=columns))


def cn_price_panels(
    codes: Iterable[str] | None = None,
    *,
    root: str | Path | None = None,
    fields: Sequence[str] = (),
    adjust: Sequence[str] = ("close",),
    optional_fields: Sequence[str] = (),
    frames: dict[str, pd.DataFrame] | None = None,
) -> dict[str, pd.DataFrame]:
    """Aligned ``date x code`` panels from the jqdata daily price zone, UTC-indexed.

    Bars with ``paused != 0`` are dropped — a halted name simply has no row that day in every
    panel at once, which is what keeps a backtest from "trading" a suspended stock. Each name in
    ``fields`` is emitted verbatim; each name in ``adjust`` additionally gets ``<field>_adj`` =
    ``field * factor`` (back-adjusted, the only prices a return may be computed from — raw
    ``close.pct_change()`` double-counts ex-dividend gaps).

    ``fields`` and ``adjust`` are **required**: a code whose vendor frame lacks one is skipped
    whole, so those panels cover exactly the same names. ``optional_fields`` are emitted per code
    only where present — the shape ``money`` needs, since not every instrument's archive carries
    yuan turnover and dropping those names from ``close`` too would change the universe.

    Reads one file at a time unless ``frames`` is supplied (see :func:`cn_iter_price_frames`).
    """
    src: Iterable[tuple[str, pd.DataFrame]] = (
        frames.items() if frames is not None else cn_iter_price_frames(codes or (), root=root)
    )
    need = {"date", "paused", *fields, *adjust} | ({"factor"} if adjust else set())
    keys = [*fields, *optional_fields, *(f"{f}_adj" for f in adjust)]
    cols: dict[str, dict[str, pd.Series]] = {k: {} for k in keys}
    for code, df in src:
        if not need.issubset(df.columns):
            continue
        d = df[df["paused"] == 0.0]
        if d.empty:
            continue
        ts = pd.to_datetime(d["date"], utc=True)
        for f in fields:
            cols[f][code] = pd.Series(d[f].to_numpy(), index=ts)
        for f in optional_fields:
            if f in d.columns:
                cols[f][code] = pd.Series(d[f].to_numpy(), index=ts)
        for f in adjust:
            cols[f"{f}_adj"][code] = pd.Series((d[f] * d["factor"]).to_numpy(), index=ts)
    return {k: pd.DataFrame(v).sort_index() for k, v in cols.items()}


def cn_adjusted_close(
    codes: Iterable[str],
    *,
    root: str | Path | None = None,
    volume_field: str = "volume",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``(back-adjusted close, turnover)`` panels for ``codes`` — the ordinary CN research pair.

    ``close * factor`` with suspended bars dropped, plus the matching turnover panel:
    ``volume_field="volume"`` for share count, ``"money"`` for yuan turnover (the size /
    liquidity control most cross-sectional pods residualize out). The turnover panel carries only
    the codes whose vendor frame actually has that column, and is empty-but-index-aligned when
    none does.
    """
    panels = cn_price_panels(codes, root=root, adjust=("close",), optional_fields=(volume_field,))
    close, turnover = panels["close_adj"], panels[volume_field]
    if turnover.empty:
        turnover = pd.DataFrame(index=close.index)
    return close, turnover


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
    r = cn_root(root)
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
    r = cn_root(root)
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
    src = CNStockSource(root=str(cn_root(root)))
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
    r = cn_root(root)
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
    r = cn_root(root)
    if freeze is None:
        freeze = cn_jqdata_freeze(r)
    jq_ff = cn_fin_forecast(root=r)
    ak = source or AksharedCNSource()
    inc = ak.fetch_guidance(periods or _recent_report_periods(freeze))
    return splice_guidance(jq_ff, inc, freeze=pd.Timestamp(freeze))


# --- universe hygiene: PIT Shenwan industry + is_st (qs-pkp) -----------------------------------------


def cn_industry_pit_long(root: str | Path | None = None) -> pd.DataFrame:
    """Raw PIT industry membership (jqdata ``industry_pit/industry_pit.parquet``).

    Columns include ``date``, ``code``, ``sw_l1`` (Shenwan level 1) and deeper levels. Each row is the
    industry assignment *as of* ``date`` — do not backfill today's map onto history.
    """
    path = cn_root(root) / "industry_pit" / "industry_pit.parquet"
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
    """Date x code Shenwan level-1 industry panel, PIT-aligned (ffill within each code, never peek ahead)."""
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
    st_dir = cn_root(root) / "is_st"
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
