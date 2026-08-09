"""Canonical macro-series catalog: one id, mapped to each vendor's symbol.

The canonical id (``UST10Y``, ``VIX``, ...) is what the rest of the codebase
keys off; the catalog translates it to the per-vendor symbol and records the
quirks needed to normalize values to a single convention:

* ``kind`` — ``rate`` (a yield in %), ``index`` (VIX/DXY level), or ``price``
  (a tradeable ETF; total-return / adjusted close is the meaningful "value").
* ``yahoo_scale`` — Yahoo quotes the CBOE rate indices x10 (``^TNX`` prints
  ``43.9`` for a 4.39% 10y yield); EODHD's ``.GBOND`` is the plain yield. The
  scale brings Yahoo onto the EODHD/percent convention so the two sources are
  interchangeable in the cache."""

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


_SERIES = [
    MacroSeries(
        "UST3M", "rate", "US3M.GBOND", "^IRX", 0.1, "US 3-month T-bill yield (%)", fred="DTB3"
    ),
    MacroSeries(
        "UST2Y", "rate", "US2Y.GBOND", None, 0.1, "US 2-year Treasury yield (%)", fred="DGS2"
    ),
    MacroSeries(
        "UST5Y", "rate", "US5Y.GBOND", "^FVX", 0.1, "US 5-year Treasury yield (%)", fred="DGS5"
    ),
    MacroSeries(
        "UST10Y", "rate", "US10Y.GBOND", "^TNX", 0.1, "US 10-year Treasury yield (%)", fred="DGS10"
    ),
    MacroSeries(
        "UST30Y", "rate", "US30Y.GBOND", "^TYX", 0.1, "US 30-year Treasury yield (%)", fred="DGS30"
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
