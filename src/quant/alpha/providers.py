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
from typing import ClassVar, Protocol, cast, runtime_checkable

import numpy as np
import pandas as pd


def _kw_dates(
    stored: pd.DatetimeIndex | None, kwargs: dict[str, object]
) -> pd.DatetimeIndex | None:
    raw = stored if stored is not None else kwargs.get("dates")
    if raw is None:
        return None
    return pd.DatetimeIndex(cast(pd.DatetimeIndex, raw))


def _kw_codes(stored: list[str] | None, kwargs: dict[str, object]) -> list[str] | None:
    raw = stored if stored is not None else kwargs.get("codes")
    if raw is None:
        return None
    return [str(c) for c in cast(list[object], raw)]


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
    (e.g. ``net_income / close``), which is the whole point of the cross-modal miner.

    Injection for hermetic tests: ``panel`` (CN) or ``records``/``dates``/``codes`` (US). US also
    lazy-loads via :class:`~quant.data.fundamentals.edgar.EdgarFundamentalSource` when
    ``records`` is omitted (``source=`` injectable); ``dates``/``codes`` may arrive from
    :func:`resolve_bundle` after it derives the ohlcv axis — same zero-call-site promise as CN.

    PIT invariant (both backends): a value is visible only on/after its filing date, and the
    *first* print of a period is used (restatements dropped, :func:`pit.first_announced`), so a
    formula can never read a number before the market could."""

    provides = ("fundamental",)

    #: Panel key -> LLM semantic card (qs-06b: cards live with the names they describe; the
    #: catalog in ``quant.alpha.field_catalog`` only aggregates). Keys MUST equal the union of
    #: the panel keys :meth:`panels` emits across markets — pinned by
    #: ``tests/alpha/test_field_catalog.py``, which runs the provider and reads them back.
    CARDS: ClassVar[dict[str, str]] = {
        # US EDGAR raw fundamentals (level, quarterly step; combine with price for a ratio)
        "net_income": (
            "USD, quarterly step (PIT). Earnings level; net_income/close ≈ earnings yield (value)."
        ),
        "equity": "USD, quarterly step (PIT). Book value; equity/close ≈ book/price (value).",
        "revenue": (
            "USD, quarterly step (PIT). Sales; revenue/close ≈ sales/price; "
            "Pct(revenue,252)=growth."
        ),
        "assets": "USD, quarterly step (PIT). Total assets; net_income/assets ≈ ROA (quality).",
        "roe": (
            "ratio, quarterly step (PIT). Net income / equity — profitability (quality). "
            "Higher=better."
        ),
        # CN jqdata valuation ratios (daily, already price-relative)
        "pe": "P/E ratio, daily (PIT). Lower=cheaper; -pe or 1/pe is the long-value sign.",
        "pb": "P/B ratio, daily (PIT). Lower=cheaper (value).",
        "ps": (
            "P/S ratio, daily (PIT). Lower=cheaper on sales; survives loss-makers where pe "
            "goes undefined (value)."
        ),
        "mcap": "market cap, daily. Size; small mcap = small-cap premium in retail markets.",
        "turnover": (
            "daily turnover ratio. Attention/liquidity; extreme high often precedes reversal."
        ),
        "npgrowth": (
            "YoY net-profit growth %, quarterly step at pubDate (PIT, jqdata "
            "inc_net_profit_year_on_year). Growth axis; stair-step, so prefer DaysSince/Rank "
            "over short ts windows."
        ),
    }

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
        codes: list[str] | None = None,
        source: object | None = None,
    ) -> None:
        self.market = market
        self._panel = panel
        self.universe = universe
        self._records = records
        self._dates = dates
        self._codes = codes
        self._source = source

    def _cn_panel(self) -> object:
        if self._panel is None:
            from quant.data.cn_ashare import cn_panel

            self._panel = cn_panel(self.universe)
        return self._panel

    def _load(self, codes: list[str]) -> pd.DataFrame:
        """Lazy EDGAR fetch when ``records`` was not injected (CN peer: cn_ashare self-load)."""
        if self._records is not None:
            return self._records
        from quant.data.fundamentals.base import FundamentalSource
        from quant.data.fundamentals.edgar import EdgarFundamentalSource

        source: FundamentalSource = (
            cast(FundamentalSource, self._source)
            if self._source is not None
            else EdgarFundamentalSource()
        )
        concepts = list(dict.fromkeys(self._US_MAP.values()))
        return source.fetch(list(codes), concepts)

    def _us_panels(self, **kwargs: object) -> dict[str, pd.DataFrame]:
        """Build PIT fundamental panels from EDGAR records on the ``dates`` axis.

        ``records`` is the EdgarFundamentalSource frame (``ticker/concept/period_end/
        filed_date/value``); ``dates``/``codes`` are the trading axis (ctor, kwargs from
        :func:`resolve_bundle`, or both). Records lazy-load via :meth:`_load` when omitted.
        """
        from quant.data.fundamentals.pit import as_of_panel, first_announced

        dates_idx = _kw_dates(self._dates, kwargs)
        codes = _kw_codes(self._codes, kwargs)
        if dates_idx is None:
            raise ValueError(
                "FundamentalProvider(us.stock) needs `dates` (trading-date axis); inject them "
                "or let resolve_bundle forward the ohlcv axis."
            )
        if self._records is None:
            if not codes:
                raise ValueError(
                    "FundamentalProvider(us.stock) needs `codes` (tickers) to autoload EDGAR "
                    "records via EdgarFundamentalSource; inject records= or pass codes."
                )
            recs = first_announced(self._load(codes))
        else:
            recs = first_announced(self._records)
        raw = {key: as_of_panel(recs, dates_idx, concept) for key, concept in self._US_MAP.items()}
        out: dict[str, pd.DataFrame] = dict(raw)
        # roe = net income / equity, both already PIT-masked to the same grid -> no lookahead.
        ni, eq = raw["net_income"], raw["equity"]
        out["roe"] = ni.div(eq).replace([np.inf, -np.inf], np.nan)
        return out

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        if market == "us.stock":
            return self._us_panels(**kwargs)
        if market != "cn.stock":
            raise NotImplementedError(f"FundamentalProvider: {market} not supported")
        panel = self._cn_panel()
        out: dict[str, pd.DataFrame] = {}
        for key, (accessor, field) in self._CN_MAP.items():
            out[key] = getattr(panel, accessor)(field)
        return out


class GuidanceProvider:
    """CN earnings guidance as a PIT surprise panel — a native earnings-surprise
    axis (no analyst estimates needed). Reads ``cn_stock/finance_extra/fin_forecast.parquet``
    (jqdata STK_FIN_FORECAST fields verbatim: ``code/pub_date/profit_ratio_min/max/type``);
    the surprise = midpoint forecast YoY-profit change %, visible only from ``pub_date``
    and forward-filled for ``window`` trading days (post-announcement drift horizon), then
    NaN. No lookahead. ``forecast`` can be injected (tests / a prebuilt frame)."""

    provides = ("guidance",)

    CARDS: ClassVar[dict[str, str]] = {
        "guidance": (
            "CN earnings-guidance surprise: midpoint forecast YoY net-profit change %, visible only "
            "from pub_date, ffilled `window` (60) trading days then NaN. Positive = upside "
            "pre-announcement; the drift horizon is the point, so DaysSince/OnUpdate beat "
            "short ts windows on this stair-step panel."
        ),
    }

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
    """CN margin trading & short selling (margin trading) as named PIT panels — a leverage/short-
    interest axis. Reads jqdata ``mtss`` (fin_value financing balance / sec_value securities-lending balance /
    fin_buy/refund). Balances dated ``d`` are disclosed after close, so every panel is
    shift(1) (yesterday's balance trades today — causal). Panels: ``margin_bal`` (financing
    balance level), ``short_ratio`` (sec/(fin+sec)), ``fin_flow`` (net financing inflow)."""

    provides = ("margin",)

    CARDS: ClassVar[dict[str, str]] = {
        "margin_bal": (
            "financing balance LEVEL (financing balance, CNY), daily, shift(1) — disclosed after close. "
            "Leverage demand; a sentiment gauge that runs hot into tops."
        ),
        "short_ratio": (
            "ratio in [0,1], daily, shift(1). CN securities-lending share sec/(fin+sec); high = crowded "
            "short / squeeze risk. Distinct from US short_interest."
        ),
        "fin_flow": (
            "net financing INFLOW (financing purchases minus repayments, CNY), daily, shift(1). The flow whose stock "
            "is margin_bal: an impulse, so it mean-reverts where the level trends."
        ),
    }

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
    """CN dragon-tiger list net seat-flow as a PIT panel — an attention / hot-money
    axis. Reads jqdata ``billboard`` (net_value per seat); aggregates net buy per (day, code),
    shift(1) (disclosed after close), forward-filled ``window`` days (attention decays).
    Panel: ``hot_net`` (aggregate net seat buying)."""

    provides = ("billboard",)

    CARDS: ClassVar[dict[str, str]] = {
        "hot_net": (
            "CN dragon-tiger list aggregate net seat buying (CNY), daily, shift(1) — disclosed after "
            "close — then ffilled `window` days as attention decays. Hot-money attention; "
            "extremes mark crowding, not direction."
        ),
    }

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
    ``short_interest``) is injectable for hermetic tests; when omitted, :meth:`_load` reads via
    :func:`quant.data.shortdata.finra.load_short_interest`. ``dates``/``codes`` may be set on
    the provider or forwarded by :func:`resolve_bundle` from the ohlcv axis. Panel key:
    ``short_interest`` (canonical; distinct from CN MarginProvider's ``short_ratio`` =
    the securities-lending balance share)."""

    provides = ("short",)

    CARDS: ClassVar[dict[str, str]] = {
        "short_interest": (
            "shares or ratio, FINRA PIT (publication_date), semi-monthly stair-step. US "
            "short crowding / squeeze fuel. Distinct from CN short_ratio."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        events: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
        codes: list[str] | None = None,
        value_col: str = "short_interest",
        root: str | None = None,
    ) -> None:
        self.market = market
        self._events = events
        self._dates = dates
        self._codes = codes
        self.value_col = value_col
        self.root = root

    def _load(self, codes: list[str] | None) -> pd.DataFrame:
        if self._events is not None:
            return self._events
        from quant.data.raw import raw_root
        from quant.data.shortdata.finra import load_short_interest

        return load_short_interest(self.root or raw_root(), symbols=codes)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.shortdata.panels import pit_align

        dates_idx = _kw_dates(self._dates, kwargs)
        codes = _kw_codes(self._codes, kwargs)
        if dates_idx is None:
            raise ValueError(
                "ShortInterestProvider needs `dates` (trading-date axis); inject them or let "
                "resolve_bundle forward the ohlcv axis — events self-load via "
                "finra.load_short_interest when omitted."
            )
        events = self._load(codes)
        if events.empty:
            return {"short_interest": pd.DataFrame()}
        panel = pit_align(events, dates_idx, value_col=self.value_col)
        return {"short_interest": panel}


class LendingProvider:
    """Securities lending / HTB fee + utilization as a PIT data axis (G5.6 / qs-1yp.12).

    Distinct from :class:`ShortInterestProvider` (crowding) and strategy-level
    ``borrow_bps_per_year`` constants. Inject ``events`` with ``symbol`` /
    ``asof_date`` / ``borrow_fee_bps`` (optional ``utilization``). Strategies that
    declare ``data_requirements=("lending",)`` skip when panels are empty via
    :func:`quant.data.lending.borrow_cost_bps`.
    """

    provides = ("lending",)

    CARDS: ClassVar[dict[str, str]] = {
        "borrow_fee_bps": (
            "annualized securities-lending fee, bps, PIT as-of print. Hard-to-borrow cost — "
            "simultaneously a real short-side cost and a crowding signal, so a long-short "
            "formula should not treat it as free alpha."
        ),
        "utilization": (
            "lending utilization in [0,1], PIT as-of print. Share of lendable supply already "
            "on loan; approaching 1 = recall / squeeze risk."
        ),
    }

    def __init__(
        self,
        *,
        events: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
    ) -> None:
        self._events = events
        self._dates = dates

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.lending import pit_lending_panel

        if self._events is None or self._dates is None:
            raise ValueError(
                "LendingProvider needs `events` (lending prints) and `dates` "
                "(trading-date axis); inject them for hermetic use or wire a vendor upstream."
            )
        if self._events.empty:
            return {"borrow_fee_bps": pd.DataFrame()}
        out: dict[str, pd.DataFrame] = {
            "borrow_fee_bps": pit_lending_panel(
                self._events, self._dates, value_col="borrow_fee_bps"
            )
        }
        if "utilization" in self._events.columns:
            out["utilization"] = pit_lending_panel(
                self._events, self._dates, value_col="utilization"
            )
        return out


class MacroProvider:
    """Macro series as market-wide panels — a regime axis (rates / VIX / spreads).

    A macro series is one value per date; it is **broadcast** across every ticker on the
    trading grid, so a cross-modal formula uses it as a regime signal — its cross-sectional
    rank is flat, but an interaction like ``Pct(close, 20) * fed_funds`` is meaningful.

    Release lag: each observation dated ``d`` becomes visible only on ``d + lag_days``
    business days, then ffilled onto the grid — never early. This is a **lag-shifted latest
    series**, not full vintage/as-released PIT (MacroStore vintages are a separate follow-up
    when the input itself is revised history). ``series`` (wide ``date x series_id``) and
    ``dates`` / ``codes`` are injectable; when ``series`` is omitted, :meth:`_load` calls
    :func:`quant.data.macro.ingest.macro_panel` for ``series_ids``. ``dates``/``codes`` may
    also arrive from :func:`resolve_bundle`'s ohlcv axis. Panel keys are **namespaced**
    ``macro_<series_id>`` so a FRED id can never collide with an OHLCV/fundamental key when
    ``resolve_bundle`` merges bundles. PIT lag (weekend-collision dedup + tz normalization)
    is delegated to :func:`quant.data.macro.macro_pit_panel`; this provider only broadcasts
    across tickers."""

    provides = ("macro",)

    #: Keyed by BARE FRED series_id — panels are namespaced ``macro_<series_id>`` and
    #: ``field_catalog.card_for`` strips the prefix. Unlisted ids still get the shape caveat.
    CARDS: ClassVar[dict[str, str]] = {
        "fed_funds": (
            "policy rate level, lag-shifted latest series (NOT full vintage PIT). Regime / "
            "discount rate; broadcast, so cross-sectionally flat."
        ),
        "gdp_yoy": (
            "YoY growth %, lag-shifted then broadcast. Growth regime; flat cross-sectionally, "
            "so its edge is the INTERACTION with a per-name signal."
        ),
        "cpi_yoy": (
            "YoY inflation %, lag-shifted then broadcast. Inflation regime; flat cross-sectionally."
        ),
        "rate_10y": (
            "10Y yield level %, lag-shifted then broadcast. Term / discount regime; flat "
            "cross-sectionally."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        series: pd.DataFrame | None = None,
        series_ids: list[str] | None = None,
        dates: pd.DatetimeIndex | None = None,
        codes: list[str] | None = None,
        lag_days: int = 1,
        start: str | None = None,
    ) -> None:
        self.market = market
        self._series = series
        self.series_ids = series_ids
        self._dates = dates
        self._codes = codes
        self.lag_days = lag_days
        self.start = start

    def _load(self, dates: pd.DatetimeIndex) -> pd.DataFrame:
        if self._series is not None:
            return self._series
        if not self.series_ids:
            raise ValueError(
                "MacroProvider needs injected `series` or `series_ids` for macro_panel autoload."
            )
        from quant.data.macro.ingest import macro_panel

        start = (
            datetime.fromisoformat(self.start).replace(tzinfo=UTC)
            if self.start
            else dates.min().to_pydatetime()
        )
        end = dates.max().to_pydatetime()
        return macro_panel(list(self.series_ids), start, end)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.macro.ingest import macro_pit_panel

        dates_idx = _kw_dates(self._dates, kwargs)
        codes = _kw_codes(self._codes, kwargs)
        if dates_idx is None or not codes:
            raise ValueError(
                "MacroProvider needs `dates` and `codes` (inject or resolve_bundle ohlcv axis) "
                "plus either injected `series` or `series_ids` for macro_panel autoload."
            )
        wide = self._load(dates_idx)
        if wide.empty:
            # Keep declared series present (empty frames) so resolve_bundle consumers see the
            # macro axis was attempted — never silently drop the requirement's keys.
            cols = list(wide.columns) if len(wide.columns) else list(self.series_ids or [])
            return {f"macro_{sid}": pd.DataFrame() for sid in cols}
        # PIT lag lives in the data plane (dedup of weekend collisions + tz normalization);
        # this provider only broadcasts the aligned value across tickers.
        # Per-series publication lag from the catalog (monthly money supply != daily rate);
        # ids the catalog does not know keep the uniform ``lag_days`` default.
        from quant.data.macro.catalog import pub_lags

        aligned = macro_pit_panel(
            wide, dates_idx, lag_days=self.lag_days, lags=pub_lags([str(c) for c in wide.columns])
        )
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


class SentimentProvider:
    """US news-sentiment as PIT panels — a cross-modal tone/attention axis.

    Reads the per-symbol EODHD daily aggregates archived by the t3 tier (``raw_sentiments``:
    ``[ts, normalized in ~[-1,1], count]``) into wide ``(date x code)`` panels. A day-*T* aggregate
    is only complete after *T* closes, so observations are made visible the **next** day and
    forward-filled ``window`` days (tone persists, then decays to NaN) — never same-day (no
    lookahead). Panels: ``sentiment_norm`` (polarity), ``sentiment_count`` (attention).

    Build from the raw (``codes`` + ``root``) or inject wide raw panels (``sentiment``/
    ``news_count``, indexed by observation date) for hermetic tests. Prior (see
    ``docs/concepts/market-sentiment-factors.md``): sentiment belongs in the **cross-section**
    (extreme + contrarian), not single-name timing — consume as a weak diversifier."""

    provides = ("sentiment",)

    CARDS: ClassVar[dict[str, str]] = {
        "sentiment_norm": (
            "news-tone polarity in ~[-1,1], daily, made visible the NEXT day then ffilled "
            "`window` days. Prior: works in the cross-section and contrarian at extremes, "
            "not as single-name timing — consume as a weak diversifier."
        ),
        "sentiment_count": (
            "news article count per day, visible the next day. Attention, not direction; "
            "pairs with sentiment_norm as its confidence weight."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        sentiment: pd.DataFrame | None = None,
        news_count: pd.DataFrame | None = None,
        codes: list[str] | None = None,
        dates: pd.DatetimeIndex | None = None,
        window: int = 5,
        root: str | None = None,
    ) -> None:
        self.market = market
        self._sentiment = sentiment
        self._news_count = news_count
        self._codes = codes
        self._dates = dates
        self.window = window
        self.root = root

    def _raw_wide(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        if self._sentiment is not None:
            count = self._news_count if self._news_count is not None else pd.DataFrame()
            return self._sentiment, count
        if not self._codes:
            raise ValueError(
                "SentimentProvider needs an injected `sentiment` panel or `codes` (+ root) "
                "to read raw_sentiments from the archive."
            )
        from quant.data.raw import raw_sentiments

        norm: dict[str, pd.Series] = {}
        cnt: dict[str, pd.Series] = {}
        for code in self._codes:
            df = raw_sentiments(code, root=self.root)
            if df.empty:
                continue
            indexed = df.set_index("ts")
            norm[code] = indexed["normalized"]
            cnt[code] = indexed["count"].astype("float64")
        return pd.DataFrame(norm).sort_index(), pd.DataFrame(cnt).sort_index()

    def _pit(self, wide: pd.DataFrame, grid: pd.DatetimeIndex) -> pd.DataFrame:
        """Make each observation visible the next day, then ffill ``window`` days onto ``grid``."""
        if wide.empty:
            return pd.DataFrame(index=grid)
        visible = wide.copy()
        visible.index = visible.index + pd.Timedelta(days=1)  # known after close → next day
        union = visible.index.union(grid)
        return visible.reindex(union).sort_index().ffill(limit=self.window).reindex(grid)

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        norm, cnt = self._raw_wide()
        if norm.empty:
            return {"sentiment_norm": pd.DataFrame(), "sentiment_count": pd.DataFrame()}
        grid = (
            pd.DatetimeIndex(self._dates)
            if self._dates is not None
            else pd.date_range(norm.index.min(), norm.index.max(), freq="B", tz="UTC")
        )
        return {"sentiment_norm": self._pit(norm, grid), "sentiment_count": self._pit(cnt, grid)}


class DividendProvider:
    """US cash dividends as a PIT panel — a shareholder-yield axis.

    Emits ``div_ttm`` = trailing-12-month cash dividend per share, from ``raw_dividends``
    (``[ts(ex-date), value]``). Computed on a daily calendar (so the 365-day window is exact
    and rolls off lapsed payers) and made visible the day after each ex-date, then sampled onto
    the trading grid. **Raw, not a ratio**: dividend *yield* is intentionally not provided — a
    cross-modal formula forms ``div_ttm / close`` by combining this with the ``ohlcv`` close
    panel, mirroring ``FundamentalProvider``'s raw-financials contract. ``dividends`` (long
    ``[code, ts, value]``) is injectable for hermetic tests."""

    provides = ("dividend",)

    CARDS: ClassVar[dict[str, str]] = {
        "div_ttm": (
            "trailing-12-month cash dividend per share (USD), daily on the trading grid, "
            "visible only the day after each ex-date (PIT). RAW, not a yield: form "
            "div_ttm/close for shareholder yield, mirroring the fundamentals contract."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        dividends: pd.DataFrame | None = None,
        codes: list[str] | None = None,
        dates: pd.DatetimeIndex | None = None,
        root: str | None = None,
    ) -> None:
        self.market = market
        self._dividends = dividends
        self._codes = codes
        self._dates = dates
        self.root = root

    def _per_code(self) -> dict[str, pd.Series]:
        """{code: Series[value] indexed by ex-date} from injection or the raw archive."""
        if self._dividends is not None:
            out: dict[str, pd.Series] = {}
            for code, grp in self._dividends.groupby("code"):
                s = pd.Series(
                    pd.to_numeric(grp["value"], errors="coerce").to_numpy(),
                    index=pd.DatetimeIndex(grp["ts"]),
                ).sort_index()
                out[str(code)] = s
            return out
        if not self._codes:
            raise ValueError(
                "DividendProvider needs injected `dividends` or `codes` (+ root) to read "
                "raw_dividends from the archive."
            )
        from quant.data.raw import raw_dividends

        per: dict[str, pd.Series] = {}
        for code in self._codes:
            df = raw_dividends(code, root=self.root)
            if df.empty:
                continue
            per[code] = df.set_index("ts")["value"]
        return per

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        per = self._per_code()
        if not per:
            return {"div_ttm": pd.DataFrame()}
        # collapse same-day payments; a dividend is visible the day after its ex-date
        visible = {code: s.groupby(s.index).sum() for code, s in per.items()}
        for code in visible:
            visible[code].index = visible[code].index + pd.Timedelta(days=1)
        lo = min(p.index.min() for p in visible.values())
        hi = max(p.index.max() for p in visible.values())
        if self._dates is not None:
            hi = max(hi, pd.DatetimeIndex(self._dates).max())  # extend so TTM rolls off past divs
        cal = pd.date_range(lo, hi, freq="D", tz="UTC")  # daily → exact 365-day window + roll-off
        cols = {c: p.reindex(cal, fill_value=0.0).rolling("365D").sum() for c, p in visible.items()}
        wide = pd.DataFrame(cols).sort_index()
        grid = (
            pd.DatetimeIndex(self._dates)
            if self._dates is not None
            else pd.date_range(lo, hi, freq="B", tz="UTC")
        )
        return {"div_ttm": wide.reindex(wide.index.union(grid)).sort_index().ffill().reindex(grid)}


class IssuanceProvider:
    """New-issuance supply as a market-wide panel — the IPO-supply top-detection axis.

    Signal #4 of the top-escape family: a cluster of new equity supply (S-1 / 424B4) at the highs
    drains the marginal buyer. This is a *market-level* gauge, so the trailing-z issuance
    intensity (``issuance.pit.issuance_intensity_z`` — supply hot vs its own history) is
    **broadcast** across every ticker on the grid (same shape contract as ``MacroProvider``);
    its cross-sectional rank is flat, but as an overlay risk-state or a regime interaction it
    is meaningful. PIT is inherited from the intensity primitive (``filing_date < t`` — a
    filing is never counted before it disseminated). ``records`` (long EDGAR issuance rows,
    ``issuance.RECORD_COLS``) is injectable for hermetic tests; ``dates``/``codes`` are the
    trading grid and universe. Panel key: ``issuance_z``."""

    provides = ("issuance",)

    CARDS: ClassVar[dict[str, str]] = {
        "issuance_z": (
            "trailing-z new-equity-supply intensity (S-1 / 424B4), daily, MARKET-WIDE and "
            "broadcast to every ticker (PIT: a filing is never counted before it "
            "disseminated). Cross-sectional rank is flat by construction — use it as a "
            "regime/overlay interaction. High = supply draining the marginal buyer."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        records: pd.DataFrame | None = None,
        dates: pd.DatetimeIndex | None = None,
        codes: list[str] | None = None,
        window_days: int = 90,
        baseline_days: int = 756,
        root: str | None = None,
    ) -> None:
        self.market = market
        self._records = records
        self._dates = dates
        self._codes = codes
        self.window_days = window_days
        self.baseline_days = baseline_days
        self.root = root

    def _issuance_records(self) -> pd.DataFrame:
        if self._records is not None:
            return self._records
        from quant.data.issuance.store import IssuanceStore

        return IssuanceStore(root=self.root).read()

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.issuance.pit import issuance_intensity_z

        if self._dates is None or not self._codes:
            raise ValueError("IssuanceProvider needs `dates` and `codes` injected.")
        grid = pd.DatetimeIndex(self._dates)
        records = self._issuance_records()
        if records.empty:
            # keep the declared axis present (empty) so resolve_bundle never silently drops it
            return {"issuance_z": pd.DataFrame()}
        z = issuance_intensity_z(
            records, grid, window_days=self.window_days, baseline_days=self.baseline_days
        )
        codes = list(self._codes)
        return {
            "issuance_z": pd.DataFrame(
                np.repeat(z.to_numpy()[:, None], len(codes), axis=1),
                index=grid,
                columns=codes,
            )
        }


class SearchTrendProvider:
    """Search-attention saturation as a market-wide panel — the hot-keyword top-detection axis.

    Signal #3 of the top-escape family: concept-keyword search interest (HBM / storage / optical interconnect) rolling
    over = attention saturated, marginal buyer thinning. Reads the as-of Trends snapshot store
    (``trends.pit.saturation_state`` — mean trailing RoC of the concept basket, strictly
    ``as_of <= t`` so a future re-normalized pull never leaks in) and **broadcasts** the
    market-level saturation across every ticker on the grid (same shape contract as
    ``MacroProvider`` / ``IssuanceProvider``). Inject a ``TrendStore`` (or ``store_root``) plus
    the concept ``keywords``; ``dates``/``codes`` are the trading grid and universe. Panel key:
    ``search_saturation``."""

    provides = ("search_trend",)

    CARDS: ClassVar[dict[str, str]] = {
        "search_saturation": (
            "concept-keyword search attention saturation (mean trailing RoC of the basket), "
            "MARKET-WIDE and broadcast to every ticker (as-of snapshots, no re-normalized "
            "future pull). Cross-sectionally flat; rolling over = attention saturated."
        ),
    }

    def __init__(
        self,
        market: str,
        *,
        keywords: list[str] | None = None,
        store: object | None = None,
        store_root: str | None = None,
        dates: pd.DatetimeIndex | None = None,
        codes: list[str] | None = None,
        roc_days: int = 30,
    ) -> None:
        self.market = market
        self.keywords = keywords
        self._store = store
        self.store_root = store_root
        self._dates = dates
        self._codes = codes
        self.roc_days = roc_days

    def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
        from quant.data.trends.pit import saturation_state
        from quant.data.trends.store import TrendStore

        if self._dates is None or not self._codes or not self.keywords:
            raise ValueError("SearchTrendProvider needs `keywords`, `dates` and `codes` injected.")
        store = self._store if self._store is not None else TrendStore(root=self.store_root)
        grid = pd.DatetimeIndex(self._dates)
        state = saturation_state(store, self.keywords, grid, roc_days=self.roc_days)  # type: ignore[arg-type]
        if state.abs().sum() == 0.0:
            # no visible snapshots on this grid → keep the axis present but empty
            return {"search_saturation": pd.DataFrame()}
        codes = list(self._codes)
        return {
            "search_saturation": pd.DataFrame(
                np.repeat(state.to_numpy()[:, None], len(codes), axis=1),
                index=grid,
                columns=codes,
            )
        }


def resolve_bundle(
    requirements: tuple[str, ...], market: str, providers: list[DataProvider], **kwargs: object
) -> dict[str, pd.DataFrame]:
    """Merge the panels from providers covering every requirement. Raises ``LookupError``
    if any requirement has no provider (fail loud, never silently drop declared data).
    Raises ``ValueError`` if two providers emit the same panel key (silent overwrite would
    corrupt cross-modal formulas).

    When ``ohlcv`` is among the requirements it is resolved **first**; its ``close`` index/
    columns are forwarded as ``dates``/``codes`` kwargs to subsequent providers (explicit
    caller kwargs still win). That is the US half of the "add provider, queue untouched"
    promise — Fundamental / Short / Macro can self-load facts without each call site wiring
    the trading axis.
    """
    ordered: tuple[str, ...] = (
        ("ohlcv", *(r for r in requirements if r != "ohlcv"))
        if "ohlcv" in requirements
        else requirements
    )
    bundle: dict[str, pd.DataFrame] = {}
    call_kw: dict[str, object] = dict(kwargs)
    for req in ordered:
        provider = next((p for p in providers if req in p.provides), None)
        if provider is None:
            raise LookupError(
                f"no DataProvider for requirement {req!r} (have: "
                f"{[k for p in providers for k in p.provides]})"
            )
        panels = provider.panels(market, **call_kw)
        clash = set(panels) & set(bundle)
        if clash:
            raise ValueError(
                f"DataProvider for {req!r} redefines panel keys already in the bundle: "
                f"{sorted(clash)}"
            )
        bundle.update(panels)
        close = bundle.get("close")
        if close is not None and not close.empty:
            call_kw.setdefault("dates", pd.DatetimeIndex(close.index))
            call_kw.setdefault("codes", [str(c) for c in close.columns])
    return bundle
