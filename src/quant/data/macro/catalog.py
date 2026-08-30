"""Canonical macro-series catalog: one id, mapped to each vendor's symbol.

The canonical id (``UST10Y``, ``VIX``, ...) is what the rest of the codebase
keys off; the catalog translates it to the per-vendor symbol and records the
quirks needed to normalize values to a single convention:

* ``kind`` — ``rate`` (a yield in %), ``index`` (VIX/DXY level), or ``price``
  (a tradeable ETF; total-return / adjusted close is the meaningful "value").
* ``yahoo_scale`` — a per-vendor unit fix. Yahoo's CBOE rate indices used to print
  x10 (``^TNX`` = ``43.9`` for 4.39%); since 2026 the v8 chart endpoint returns the
  plain percent (``4.72``), so the UST rows carry ``1.0`` (the 0.1 legacy scale wrote
  0.47 into the July-2026 tail of UST10Y once EODHD lapsed — fixed 2026-08-23). Keep the
  field: it is the only place a vendor unit quirk may live."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MacroSeries:
    id: str
    kind: str  # "rate" | "index" | "price"
    eodhd: str | None
    yahoo: str | None
    yahoo_scale: float = 1.0
    description: str = ""
    cboe: str | None = None  # CBOE CDN file stem (vol indices), served by CBOEIndexSource
    deribit: str | None = (
        None  # Deribit currency (DVOL implied-vol index), served by DeribitVolSource
    )
    fred: str | None = None  # FRED/ALFRED id — vintage PIT + OpenBB second-source recon
    structure: str | None = None  # structure-ratio adapter tag (qs-hcm)
    # --- macroflow axis (2026-08-23 spec) ------------------------------------------
    dbnomics: str | None = None  # "PROVIDER/DATASET/SERIES" served by DBnomicsSource
    defillama: str | None = None  # DefiLlama stablecoin aggregate tag ("stablecoins_total")
    okx_stat: str | None = None  # OKX contract stat "CCY:oi" | "CCY:vol" (USD)
    polymarket: str | None = None  # stitched prediction-market rule tag ("fed_cut_next")
    eastmoney: str | None = None  # Eastmoney data-center "report:COLUMN" (CN money supply)
    freq: str = "D"  # native observation frequency: D / W / M
    pub_lag_bdays: int = 1  # publication lag in business days — PIT alignment uses this
    group: str = ""  # liquidity / money / rates / vol / credit / crypto / prediction / ref
    country: str = "US"


_SERIES = [
    MacroSeries(
        "UST3M", "rate", "US3M.GBOND", "^IRX", 1.0, "US 3-month T-bill yield (%)", fred="DTB3"
    ),
    MacroSeries(
        "UST2Y", "rate", "US2Y.GBOND", None, 1.0, "US 2-year Treasury yield (%)", fred="DGS2"
    ),
    MacroSeries(
        "UST5Y", "rate", "US5Y.GBOND", "^FVX", 1.0, "US 5-year Treasury yield (%)", fred="DGS5"
    ),
    MacroSeries(
        "UST10Y", "rate", "US10Y.GBOND", "^TNX", 1.0, "US 10-year Treasury yield (%)", fred="DGS10"
    ),
    MacroSeries(
        "UST30Y", "rate", "US30Y.GBOND", "^TYX", 1.0, "US 30-year Treasury yield (%)", fred="DGS30"
    ),
    MacroSeries("VIX", "index", "VIX.INDX", "^VIX", 1.0, "CBOE volatility index", fred="VIXCLS"),
    # Revised macro aggregates — meaningful ONLY through vintage= (ALFRED PIT snapshots):
    # the default (latest) file bakes in years of revisions and is NOT what was knowable.
    MacroSeries(
        "UNRATE",
        "rate",
        None,
        None,
        1.0,
        "US unemployment rate (%, monthly; heavily revised — use vintage= for PIT)",
        fred="UNRATE",
    ),
    # Volatility term structure + vol-of-vol (options-implied). Served free by the
    # CBOE CDN (deep history: VVIX 2006, VIX3M 2009); enables vol-carry / a
    # term-structure-aware VRP. VIX3M/VIX ratio is the classic VXX/SVXY roll signal.
    MacroSeries("VIX9D", "index", None, None, 1.0, "CBOE 9-day VIX (short-end)", cboe="VIX9D"),
    MacroSeries("VIX3M", "index", None, None, 1.0, "CBOE 3-month VIX (ex-VXV)", cboe="VIX3M"),
    MacroSeries("VIX6M", "index", None, None, 1.0, "CBOE 6-month VIX", cboe="VIX6M"),
    MacroSeries("VVIX", "index", None, None, 1.0, "CBOE VVIX (vol-of-vol)", cboe="VVIX"),
    # Crypto implied-vol indices - the "crypto VIX". Deribit public API, free/keyless
    # (BTC DVOL from 2021). Same annualized-percent convention as VIX, so the VRP /
    # vol-target machinery reads it via macro_panel just like the equity leg.
    MacroSeries(
        "DVOL_BTC", "index", None, None, 1.0, "Deribit BTC DVOL (implied vol)", deribit="BTC"
    ),
    MacroSeries(
        "DVOL_ETH", "index", None, None, 1.0, "Deribit ETH DVOL (implied vol)", deribit="ETH"
    ),
    MacroSeries("DXY", "index", "DXY.INDX", "DX-Y.NYB", 1.0, "US dollar index"),
    MacroSeries(
        "HYG", "price", "HYG.US", "HYG", 1.0, "iShares high-yield credit ETF (total return)"
    ),
    MacroSeries("LQD", "price", "LQD.US", "LQD", 1.0, "iShares IG credit ETF (total return)"),
    # Cross-market risk-asset references — different markets sharing one global
    # risk-on/off pulse, used to test the indicators' cross-market consistency.
    MacroSeries("SPX", "price", "SPY.US", "SPY", 1.0, "US equity (SPY total return)"),
    MacroSeries("EEM", "price", "EEM.US", "EEM", 1.0, "Emerging-market equity (total return)"),
    MacroSeries("EURUSD", "price", "EURUSD.FOREX", "EURUSD=X", 1.0, "EUR/USD spot"),
    MacroSeries("BTC", "price", "BTC-USD.CC", "BTC-USD", 1.0, "Bitcoin / USD"),
    MacroSeries("ETH", "price", "ETH-USD.CC", "ETH-USD", 1.0, "Ethereum / USD"),
    # Market structure ratios (qs-hcm) — derivatives/spot activity as regime features.
    # Extreme trailing-z drift triggers structure_window research, not auto-trades.
    MacroSeries(
        "PCR_TOTAL",
        "index",
        None,
        None,
        1.0,
        "CBOE total put/call ratio (daily)",
        structure="cboe_volume",
    ),
    MacroSeries(
        "CBOE_OPT_VOL",
        "index",
        None,
        None,
        1.0,
        "CBOE total options volume (contracts, daily)",
        structure="cboe_volume",
    ),
    MacroSeries(
        "CME_ES_VOL",
        "index",
        None,
        None,
        1.0,
        "CME E-mini S&P volume (daily; fixture / mirrored CSV)",
        structure="cme_volume",
    ),
    MacroSeries(
        "US_DERIV_SPOT_VOL_RATIO",
        "index",
        None,
        None,
        1.0,
        "Monthly (CBOE opt + CME ES) / SPY share volume",
        structure="us_ratio",
    ),
    MacroSeries(
        "CRYPTO_PERP_SPOT_VOL_RATIO",
        "index",
        None,
        None,
        1.0,
        "Monthly OKX BTC perp quote vol / spot quote vol",
        structure="okx",
    ),
    # --- short-term interbank rates, one per currency (qs-dny3) -------------------
    # The FX carry differential is the difference between two of these. OECD's
    # "3-month or 90-day rates and yields: interbank rates", monthly, served keyless by
    # FredCsvMacroSource. These are *market* rates: observable when they happen and
    # effectively never revised, which is why a non-vintage source is adequate here and
    # would not be for GDP or payrolls. TRY is deliberately absent — its series ends
    # 2008-04, and excluding a currency for data availability is a decision that must be
    # made before any return is computed.
    *[
        MacroSeries(
            f"SR_{ccy}",
            "rate",
            None,
            None,
            1.0,
            f"{name} 3-month interbank rate (%)",
            fred=f"IR3TIB01{iso}M156N",
        )
        for ccy, iso, name in [
            ("USD", "US", "United States"),
            ("EUR", "EZ", "Euro area"),
            ("JPY", "JP", "Japan"),
            ("GBP", "GB", "United Kingdom"),
            ("CHF", "CH", "Switzerland"),
            ("AUD", "AU", "Australia"),
            ("NZD", "NZ", "New Zealand"),
            ("CAD", "CA", "Canada"),
            ("SEK", "SE", "Sweden"),
            ("NOK", "NO", "Norway"),
            ("MXN", "MX", "Mexico"),
            ("ZAR", "ZA", "South Africa"),
            ("PLN", "PL", "Poland"),
            ("HUF", "HU", "Hungary"),
            ("CZK", "CZ", "Czechia"),
        ]
    ],
]


# --- macroflow: global liquidity / money / funding-rate axis (spec 2026-08-23) -------
# Everything here is served keyless. ``pub_lag_bdays`` is the publication lag that
# ``macro_pit_panel`` applies per column: Fed H.4.1 is released Thursday for the prior
# Wednesday (1 bday); US M1/M2 (H.6) about 3-4 weeks after month end; ECB BSI ~4 weeks;
# NBS China money supply ~2 weeks but the DBnomics mirror trails further (conservative 25);
# IMF IFS Japan broad money trails by months (conservative 60). Daily market rates and
# on-chain aggregates are visible next day. Values are level units as published.
def _mf(
    sid: str,
    kind: str,
    desc: str,
    *,
    group: str,
    country: str = "US",
    freq: str = "D",
    lag: int = 1,
    **vendor: str | None,
) -> MacroSeries:
    return MacroSeries(
        sid,
        kind,
        None,
        vendor.pop("yahoo", None),
        1.0,
        desc,
        freq=freq,
        pub_lag_bdays=lag,
        group=group,
        country=country,
        **vendor,
    )


_MACROFLOW = [
    # Fed balance sheet & plumbing (weekly H.4.1 / daily)
    _mf(
        "FED_WALCL",
        "index",
        "Fed total assets (WALCL, $mn, weekly Wed)",
        group="liquidity",
        freq="W",
        lag=1,
        fred="WALCL",
    ),
    _mf(
        "US_TGA",
        "index",
        "Treasury General Account at the Fed (WTREGEN, $mn, weekly)",
        group="liquidity",
        freq="W",
        lag=1,
        fred="WTREGEN",
    ),
    _mf(
        "FED_RRP",
        "index",
        "Overnight reverse repo usage (RRPONTSYD, $bn, daily)",
        group="liquidity",
        freq="D",
        lag=1,
        fred="RRPONTSYD",
    ),
    _mf(
        "FED_RESERVES",
        "index",
        "Reserve balances with Fed banks (WRESBAL, $mn, weekly)",
        group="liquidity",
        freq="W",
        lag=1,
        fred="WRESBAL",
    ),
    _mf(
        "US_MBASE",
        "index",
        "US monetary base (BOGMBASE, $bn, monthly)",
        group="money",
        freq="M",
        lag=20,
        fred="BOGMBASE",
    ),
    # Money supply — US / EA / JP / CN / UK
    _mf(
        "M1_US",
        "index",
        "US M1 (M1SL, $bn, monthly SA)",
        group="money",
        freq="M",
        lag=20,
        fred="M1SL",
    ),
    _mf(
        "M2_US",
        "index",
        "US M2 (M2SL, $bn, monthly SA)",
        group="money",
        freq="M",
        lag=20,
        fred="M2SL",
    ),
    _mf(
        "M1_EA",
        "index",
        "Euro area M1 (ECB BSI, EUR mn, monthly)",
        group="money",
        country="EA",
        freq="M",
        lag=22,
        dbnomics="ECB/BSI/M.U2.Y.V.M10.X.1.U2.2300.Z01.E",
    ),
    _mf(
        "M2_EA",
        "index",
        "Euro area M2 (ECB BSI, EUR mn, monthly)",
        group="money",
        country="EA",
        freq="M",
        lag=22,
        dbnomics="ECB/BSI/M.U2.Y.V.M20.X.1.U2.2300.Z01.E",
    ),
    _mf(
        "M0_CN",
        "index",
        "China M0 currency in circulation (Eastmoney 2008->, NBS mirror fallback; CNY 100mn, monthly)",
        group="money",
        country="CN",
        freq="M",
        lag=25,
        eastmoney="currency_supply:FREE_CASH",
        dbnomics="NBS/M_A0D01/A0D0105",
    ),
    _mf(
        "M1_CN",
        "index",
        "China M1 (Eastmoney 2008->, NBS mirror fallback; CNY 100mn, monthly)",
        group="money",
        country="CN",
        freq="M",
        lag=25,
        eastmoney="currency_supply:CURRENCY",
        dbnomics="NBS/M_A0D01/A0D0103",
    ),
    _mf(
        "M2_CN",
        "index",
        "China M2 (Eastmoney 2008->, NBS mirror fallback; CNY 100mn, monthly)",
        group="money",
        country="CN",
        freq="M",
        lag=25,
        eastmoney="currency_supply:BASIC_CURRENCY",
        dbnomics="NBS/M_A0D01/A0D0101",
    ),
    _mf(
        "M2_JP",
        "index",
        "Japan broad money (IMF IFS FMB_XDC, JPY mn, monthly)",
        group="money",
        country="JP",
        freq="M",
        lag=60,
        dbnomics="IMF/IFS/M.JP.FMB_XDC",
    ),
    # Central-bank balance sheets & policy / funding rates
    _mf(
        "ECB_ASSETS",
        "index",
        "ECB total assets (ECBASSETSW, EUR mn, weekly)",
        group="liquidity",
        country="EA",
        freq="W",
        lag=3,
        fred="ECBASSETSW",
    ),
    _mf(
        "BOJ_ASSETS",
        "index",
        "BoJ total assets (JPNASSETS, JPY 100mn, monthly)",
        group="liquidity",
        country="JP",
        freq="M",
        lag=10,
        fred="JPNASSETS",
    ),
    _mf(
        "ECB_DFR",
        "rate",
        "ECB deposit facility rate (%)",
        group="rates",
        country="EA",
        fred="ECBDFR",
    ),
    _mf("SOFR", "rate", "Secured overnight financing rate (%)", group="rates", fred="SOFR"),
    _mf("EFFR", "rate", "Effective fed funds rate (%)", group="rates", fred="EFFR"),
    _mf("IORB", "rate", "Interest on reserve balances (%)", group="rates", fred="IORB"),
    _mf(
        "SONIA",
        "rate",
        "Sterling overnight index average (%)",
        group="rates",
        country="GB",
        fred="IUDSOIA",
    ),
    _mf(
        "FED_DISCOUNT",
        "rate",
        "Fed primary credit (discount window) rate (%)",
        group="rates",
        fred="DPCREDIT",
    ),
    # Credit / vol / FX
    _mf(
        "HY_OAS",
        "rate",
        "ICE BofA US HY option-adjusted spread (%)",
        group="credit",
        fred="BAMLH0A0HYM2",
    ),
    _mf("IG_OAS", "rate", "ICE BofA US IG corporate OAS (%)", group="credit", fred="BAMLC0A0CM"),
    _mf("MOVE", "index", "ICE BofAML MOVE rates-vol index", group="vol", yahoo="^MOVE"),
    _mf("USDJPY", "price", "USD/JPY (DEXJPUS)", group="ref", country="JP", fred="DEXJPUS"),
    _mf("USDCNY", "price", "USD/CNY (DEXCHUS)", group="ref", country="CN", fred="DEXCHUS"),
    _mf(
        "DXY_BROAD",
        "index",
        "Trade-weighted broad dollar index (DTWEXBGS)",
        group="ref",
        fred="DTWEXBGS",
    ),
    # Crypto on-chain / derivatives liquidity
    _mf(
        "STABLECOIN_MCAP",
        "index",
        "Total stablecoin circulating (DefiLlama, USD)",
        group="crypto",
        country="XX",
        defillama="stablecoins_total",
    ),
    _mf(
        "OKX_BTC_OI_USD",
        "index",
        "OKX BTC contracts open interest (USD, daily)",
        group="crypto",
        country="XX",
        okx_stat="BTC:oi",
    ),
    _mf(
        "OKX_BTC_CVOL_USD",
        "index",
        "OKX BTC contracts 24h volume (USD, daily)",
        group="crypto",
        country="XX",
        okx_stat="BTC:vol",
    ),
    _mf(
        "OKX_ETH_OI_USD",
        "index",
        "OKX ETH contracts open interest (USD, daily)",
        group="crypto",
        country="XX",
        okx_stat="ETH:oi",
    ),
    # Prediction market
    _mf(
        "PM_FED_CUT_NEXT",
        "index",
        "Polymarket P(cut at next FOMC), stitched across meetings",
        group="prediction",
        polymarket="fed_cut_next",
    ),
]
_SERIES.extend(_MACROFLOW)

SERIES: dict[str, MacroSeries] = {s.id: s for s in _SERIES}


def get_series(series_id: str) -> MacroSeries:
    if series_id not in SERIES:
        raise KeyError(f"unknown macro series {series_id!r}; known: {sorted(SERIES)}")
    return SERIES[series_id]


def fred_backed_ids() -> list[str]:
    """Canonical ids with a FRED/ALFRED map — OpenBB second-source recon universe.

    These ids are the catalog bridge for :class:`~quant.data.openbb.macro_src.OpenBBMacroSource`
    and :func:`~quant.data.openbb.macro_recon.reconcile_catalog_openbb`. Latest FRED values
    via OpenBB are **non-PIT**; revised aggregates still need ``vintage=`` / ALFRED.
    """
    return sorted(s.id for s in _SERIES if s.fred)


def pub_lags(series_ids: list[str] | None = None) -> dict[str, int]:
    """Per-series publication lag (business days) — the PIT contract for ``macro_pit_panel``."""
    ids = series_ids if series_ids is not None else list(SERIES)
    return {sid: SERIES[sid].pub_lag_bdays for sid in ids if sid in SERIES}


def ids_by_group(*groups: str) -> list[str]:
    """Canonical ids whose ``group`` is in ``groups`` (macroflow axis selector)."""
    return [s.id for s in _SERIES if s.group in groups]


def macroflow_ids() -> list[str]:
    return [s.id for s in _MACROFLOW]
