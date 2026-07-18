"""Data providers for the decoupled alpha queue — the requirement->panels registry.

A ``DataProvider`` declares which data-requirement keys it ``provides`` and returns the
corresponding wide (date x code) panels for a market. ``resolve_bundle`` merges the
providers needed to satisfy an alpha's ``data_requirements`` into one bundle. This is the
seam that decouples alphas from data: an alpha declares ``("ohlcv", "fundamental")``, the
queue finds providers covering those keys and injects their panels — adding a new data
source is registering a new provider here, nothing in the queue changes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import ClassVar, Protocol, runtime_checkable

import numpy as np
import pandas as pd


@runtime_checkable
class DataProvider(Protocol):
    provides: tuple[str, ...]

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]: ...


class OHLCVProvider:
    """The default price provider: wraps the panel-stage :func:`quant.data.ohlcv_panels`
    dispatcher (survivorship-free, cleaned, PIT-masked per market). Renames ``open`` ->
    ``open_`` for the formula namespace."""

    provides = ("ohlcv",)

    def __init__(
        self,
        start: str = "2010-01-01",
        codes: list[str] | None = None,
        cn_universe: str = "hs300+zz500",
    ) -> None:
        self.start = start
        self.codes = codes
        self.cn_universe = cn_universe

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.panel import ohlcv_panels

        since = datetime.fromisoformat(self.start).replace(tzinfo=UTC)
        out = ohlcv_panels(
            market,
            since,
            datetime.now(tz=UTC),
            codes=self.codes,
            cn_universe=self.cn_universe,
        )
        if "open" in out:
            out["open_"] = out["open"]
        return out


class FundamentalProvider:
    """Supplies named fundamental panels so value / quality / growth alphas read them by name.

    CN is backed by ``cn_ashare.CnPanel`` (jqdata daily valuation + pubDate financials, PIT,
    no lookahead) and exposes the ratio names jqdata pre-computes (pe/pb/ps/mcap/turnover/roe/
    npgrowth). US is backed by EDGAR company-facts through ``pit.as_of_panel``: EDGAR carries
    only the *raw* financials (a filing's net income, equity, …), never price, so the US keys
    are those raw concepts plus the ratios computable from them alone (``roe``). Price-relative
    ratios (earnings yield, book/price, …) are intentionally NOT provided here — a cross-modal
    formula forms them by combining a raw fundamental panel with the ``ohlcv`` ``close`` panel
    (e.g. ``net_income / close``), which is the whole point of the cross-modal miner. Both
    backends can be injected (``panel`` for CN, ``records``/``dates`` for US) for hermetic tests.

    PIT invariant (both backends): a value is visible only on/after its filing date, and the
    *first* print of a period is used (restatements dropped, :func:`pit.first_announced`), so a
    formula can never read a number before the market could."""

    provides = ("fundamental",)

    # our stable name -> (accessor, field). valuation = daily PIT-masked; fundamental = pubDate.
    _CN_MAP: ClassVar[dict[str, tuple[str, str]]] = {
        "pe": ("valuation", "pe_ratio"),
        "pb": ("valuation", "pb_ratio"),
        "ps": ("valuation", "ps_ratio"),
        "mcap": ("valuation", "market_cap"),
        "turnover": ("valuation", "turnover_ratio"),
        "roe": ("fundamental", "roe"),
        "npgrowth": ("fundamental", "inc_net_profit_year_on_year"),
    }

    # US stable name -> EDGAR us-gaap XBRL concept (the raw financials EDGAR actually carries).
    # ``roe`` is derived (net_income / equity), both PIT-aligned. YoY growth (``npgrowth``) needs
    # annual-duration selection (``pit.select_duration``) and is a follow-up, not faked here.
    _US_MAP: ClassVar[dict[str, str]] = {
        "net_income": "NetIncomeLoss",
        "equity": "StockholdersEquity",
        "revenue": "Revenues",
        "assets": "Assets",
    }

    def __init__(
        self,
        market: str,
        *,
        panel: object | None = None,
        universe: str = "hs300+zz500",
        records: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
    ) -> None:
        self.market = market
        self._panel = panel
        self.universe = universe
        self._records = records
        self._dates = dates

    def _cn_panel(self) -> object:
        if self._panel is None:
            from quant.data.cn_ashare import cn_panel

            self._panel = cn_panel(self.universe)
        return self._panel

    def _us_panels(self) -> dict[str, pd.DataFrame]:
        """Build PIT fundamental panels from EDGAR records on the ``dates`` axis.

        ``records`` is the EdgarFundamentalSource frame (``ticker/concept/period_end/
        filed_date/value``); ``dates`` is the trading-date axis to align onto (pass the same
        axis the ``ohlcv`` panel uses so cross-modal formulas line up). Both are injectable.
        """
        from quant.data.fundamentals.pit import as_of_panel, first_announced

        if self._records is None or self._dates is None:
            raise ValueError(
                "FundamentalProvider(us.stock) needs `records` (EDGAR facts) and `dates` "
                "(trading-date axis); inject them or build via EdgarFundamentalSource upstream."
            )
        recs = first_announced(self._records)  # drop restatements — first print only
        raw = {
            key: as_of_panel(recs, self._dates, concept) for key, concept in self._US_MAP.items()
        }
        out: dict[str, pd.DataFrame] = dict(raw)
        # roe = net income / equity, both already PIT-masked to the same grid -> no lookahead.
        ni, eq = raw["net_income"], raw["equity"]
        out["roe"] = ni.div(eq).replace([np.inf, -np.inf], np.nan)
        return out

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        if market == "us.stock":
            return self._us_panels()
        if market != "cn.stock":
            raise NotImplementedError(f"FundamentalProvider: {market} not supported")
        panel = self._cn_panel()
        out: dict[str, pd.DataFrame] = {}
        for key, (accessor, field) in self._CN_MAP.items():
            out[key] = getattr(panel, accessor)(field)
        return out


class GuidanceProvider:
    """CN 业绩预告 (earnings guidance) as a PIT surprise panel — a native earnings-surprise
    axis (no analyst estimates needed). Reads ``cn_stock/finance_extra/fin_forecast.parquet``
    (jqdata STK_FIN_FORECAST fields verbatim: ``code/pub_date/profit_ratio_min/max/type``);
    the surprise = midpoint forecast YoY-profit change %, visible only from ``pub_date``
    and forward-filled for ``window`` trading days (post-announcement drift horizon), then
    NaN. No lookahead. ``forecast`` can be injected (tests / a prebuilt frame)."""

    provides = ("guidance",)

    def __init__(
        self,
        market: str,
        *,
        forecast: pd.DataFrame | None = None,
        window: int = 60,
        root: str | None = None,
    ) -> None:
        self.market = market
        self._forecast = forecast
        self.window = window
        self.root = root

    def _load(self) -> pd.DataFrame:
        if self._forecast is not None:
            return self._forecast
        # data tier owns raw access — never open ~/dataset from the alpha tier.
        from quant.data.cn_ashare import cn_fin_forecast

        return cn_fin_forecast(self.root)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        df = self._load()
        cols = {"code", "pub_date", "profit_ratio_min", "profit_ratio_max"}
        if df.empty or not cols <= set(df.columns):
            return {"guidance": pd.DataFrame()}
        surprise = (
            pd.to_numeric(df["profit_ratio_min"], errors="coerce")
            + pd.to_numeric(df["profit_ratio_max"], errors="coerce")
        ) / 2.0
        ev = pd.DataFrame(
            {"pub": pd.to_datetime(df["pub_date"], utc=True), "code": df["code"], "s": surprise}
        ).dropna(subset=["pub", "s"])
        if ev.empty:
            return {"guidance": pd.DataFrame()}
        # latest guidance per (pub_date, code), then a daily grid ffilled for `window` days
        wide = ev.pivot_table(index="pub", columns="code", values="s", aggfunc="last")
        # extend the grid `window` business days past the last announcement so the
        # post-announcement drift horizon is represented (ffill fills that window then NaN).
        end = wide.index.max() + pd.tseries.offsets.BDay(self.window)
        grid = pd.date_range(wide.index.min(), end, freq="B", tz="UTC")
        return {"guidance": wide.reindex(grid).ffill(limit=self.window)}


class MarginProvider:
    """CN margin trading & short selling (两融) as named PIT panels — a leverage/short-
    interest axis. Reads jqdata ``mtss`` (fin_value 融资余额 / sec_value 融券余额 /
    fin_buy/refund). Balances dated ``d`` are disclosed after close, so every panel is
    shift(1) (yesterday's balance trades today — causal). Panels: ``margin_bal`` (financing
    balance level), ``short_ratio`` (sec/(fin+sec)), ``fin_flow`` (net financing inflow)."""

    provides = ("margin",)

    def __init__(
        self, market: str, *, mtss: pd.DataFrame | None = None, root: str | None = None
    ) -> None:
        self.market = market
        self._mtss = mtss
        self.root = root

    def _load(self) -> pd.DataFrame:
        if self._mtss is not None:
            return self._mtss
        from quant.data.cn_ashare import cn_mtss

        return cn_mtss(self.root)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        df = self._load()
        need = {"date", "sec_code", "fin_value", "sec_value"}
        empty = {k: pd.DataFrame() for k in ("margin_bal", "short_ratio", "fin_flow")}
        if df.empty or not need <= set(df.columns):
            return empty
        d = df.copy()
        d["date"] = pd.to_datetime(d["date"], utc=True)
        fin = d.pivot_table(index="date", columns="sec_code", values="fin_value", aggfunc="last")
        sec = d.pivot_table(index="date", columns="sec_code", values="sec_value", aggfunc="last")
        buy = d.pivot_table(
            index="date", columns="sec_code", values="fin_buy_value", aggfunc="last"
        )
        ref = d.pivot_table(
            index="date", columns="sec_code", values="fin_refund_value", aggfunc="last"
        )
        short_ratio = sec / (fin + sec + 1e-9)
        fin_flow = (buy.fillna(0.0) - ref.fillna(0.0)) if not buy.empty else fin * 0.0
        # causal: disclosed after close -> usable next day
        return {
            "margin_bal": fin.shift(1),
            "short_ratio": short_ratio.shift(1),
            "fin_flow": fin_flow.shift(1),
        }


class BillboardProvider:
    """CN dragon-tiger list (龙虎榜) net seat-flow as a PIT panel — an attention / hot-money
    axis. Reads jqdata ``billboard`` (net_value per seat); aggregates net buy per (day, code),
    shift(1) (disclosed after close), forward-filled ``window`` days (attention decays).
    Panel: ``hot_net`` (aggregate net seat buying)."""

    provides = ("billboard",)

    def __init__(
        self,
        market: str,
        *,
        billboard: pd.DataFrame | None = None,
        window: int = 5,
        root: str | None = None,
    ) -> None:
        self.market = market
        self._bb = billboard
        self.window = window
        self.root = root

    def _load(self) -> pd.DataFrame:
        if self._bb is not None:
            return self._bb
        from quant.data.cn_ashare import cn_billboard

        return cn_billboard(self.root)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        df = self._load()
        if df.empty or not {"code", "day", "net_value"} <= set(df.columns):
            return {"hot_net": pd.DataFrame()}
        d = df.copy()
        d["day"] = pd.to_datetime(d["day"], utc=True)
        agg = d.groupby(["day", "code"])["net_value"].sum().unstack("code")
        grid = pd.date_range(agg.index.min(), agg.index.max(), freq="B", tz="UTC")
        return {"hot_net": agg.reindex(grid).shift(1).ffill(limit=self.window)}


class ShortInterestProvider:
    """US short interest as a PIT panel — a crowded-short / squeeze-risk axis.

    FINRA publishes short interest with a settlement + dissemination lag, so a value is only
    tradeable from its ``publication_date``. :func:`shortdata.pit_align` enforces exactly that
    (NaN before publication, ffill after). ``events`` (``symbol``/``publication_date``/
    ``short_interest``) is injectable for hermetic tests; ``dates`` is the trading-date axis to
    align onto. Panel key: ``short_interest`` (canonical; distinct from CN MarginProvider's
    ``short_ratio`` = 融券余额占比)."""

    provides = ("short",)

    def __init__(
        self,
        market: str,
        *,
        events: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
        value_col: str = "short_interest",
    ) -> None:
        self.market = market
        self._events = events
        self._dates = dates
        self.value_col = value_col

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.shortdata.panels import pit_align

        if self._events is None or self._dates is None:
            raise ValueError(
                "ShortInterestProvider needs `events` (FINRA short interest) and `dates` "
                "(trading-date axis); inject them or build via the shortdata layer upstream."
            )
        if self._events.empty:
            return {"short_interest": pd.DataFrame()}
        panel = pit_align(self._events, self._dates, value_col=self.value_col)
        return {"short_interest": panel}


class MacroProvider:
    """Macro series as market-wide panels — a regime axis (rates / VIX / spreads).

    A macro series is one value per date; it is **broadcast** across every ticker on the
    trading grid, so a cross-modal formula uses it as a regime signal — its cross-sectional
    rank is flat, but an interaction like ``Pct(close, 20) * fed_funds`` is meaningful.

    Release lag: each observation dated ``d`` becomes visible only on ``d + lag_days``
    business days, then ffilled onto the grid — never early. This is a **lag-shifted latest
    series**, not full vintage/as-released PIT (MacroStore vintages are a separate follow-up
    when the input itself is revised history). ``series`` (wide ``date x series_id``) and
    ``dates`` / ``codes`` are injectable; panel keys are **namespaced** ``macro_<series_id>``
    so a FRED id can never collide with an OHLCV/fundamental key when ``resolve_bundle`` merges
    bundles. PIT lag (weekend-collision dedup + tz normalization) is delegated to
    :func:`quant.data.macro.macro_pit_panel`; this provider only broadcasts across tickers."""

    provides = ("macro",)

    def __init__(
        self,
        market: str,
        *,
        series: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
        codes: list[str] | None = None,
        lag_days: int = 1,
    ) -> None:
        self.market = market
        self._series = series
        self._dates = dates
        self._codes = codes
        self.lag_days = lag_days

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.macro.ingest import macro_pit_panel

        if self._series is None or self._dates is None or not self._codes:
            raise ValueError("MacroProvider needs `series`, `dates` and `codes` injected.")
        wide = self._series
        if wide.empty:
            # Keep declared series present (empty frames) so resolve_bundle consumers see the
            # macro axis was attempted — never silently drop the requirement's keys.
            return {f"macro_{sid}": pd.DataFrame() for sid in wide.columns}
        # PIT lag lives in the data plane (dedup of weekend collisions + tz normalization);
        # this provider only broadcasts the aligned value across tickers.
        aligned = macro_pit_panel(wide, pd.DatetimeIndex(self._dates), lag_days=self.lag_days)
        codes = list(self._codes)
        # keys namespaced `macro_<sid>` so a FRED id can never collide with an OHLCV/fundamental
        # key when resolve_bundle merges bundles (e.g. a series literally named "close").
        return {
            f"macro_{sid}": pd.DataFrame(
                np.repeat(aligned[sid].to_numpy()[:, None], len(codes), axis=1),
                index=aligned.index,
                columns=codes,
            )
            for sid in aligned.columns
        }


def resolve_bundle(
    requirements: tuple[str, ...], market: str, providers: list[DataProvider], **kwargs: object
) -> dict[str, pd.DataFrame]:
    """Merge the panels from providers covering every requirement. Raises ``LookupError``
    if any requirement has no provider (fail loud, never silently drop declared data).
    Raises ``ValueError`` if two providers emit the same panel key (silent overwrite would
    corrupt cross-modal formulas)."""
    bundle: dict[str, pd.DataFrame] = {}
    for req in requirements:
        provider = next((p for p in providers if req in p.provides), None)
        if provider is None:
            raise LookupError(
                f"no DataProvider for requirement {req!r} (have: "
                f"{[k for p in providers for k in p.provides]})"
            )
        panels = provider.panels(market, **kwargs)
        clash = set(panels) & set(bundle)
        if clash:
            raise ValueError(
                f"DataProvider for {req!r} redefines panel keys already in the bundle: "
                f"{sorted(clash)}"
            )
        bundle.update(panels)
    return bundle
