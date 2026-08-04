"""Build every crisis axis from the archived free data. One place, stated lags.

Two stacks, because history and breadth trade off directly:

* ``french`` — 1926-07 onwards, price path plus Ken French's breadth and
  valuation spread. Sixteen crashes, five top axes.
* ``full`` — 1990 onwards, adding the things a price series cannot see: survey
  consensus, margin leverage, IPO supply, options-implied tail pricing, CAPE.
  Seven crashes, ten top axes.

Reporting both is the point. If the long-history stack works and the short one
does not, the extra axes are noise; if the reverse, the effect needs data that
only exists for a third of the sample and the honest sample size is seven.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pandas as pd

from quant.alpha.crisis import (
    CrisisComponents,
    acceleration_state,
    complacency_state,
    concentration_state,
    consensus_state,
    credit_stress_state,
    drawdown_maturity_state,
    fragility_state,
    leverage_state,
    liquidity_state,
    oversold_state,
    term_spread_state,
    valuation_spread_state,
)
from quant.alpha.crisis.states import MIN_HISTORY, extremeness


def lake_root() -> Path:
    """The shared raw lake beside the main checkout, not the per-worktree copy."""
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parent,
    ).stdout.strip()
    main_lake = (Path(common).resolve().parent / "data" / "raw").resolve()
    return main_lake


def _read(path: Path) -> pd.DataFrame:
    frame = pd.read_parquet(path)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.set_index("date").sort_index()


def _lag(series: pd.Series, days: int) -> pd.Series:
    """Shift an observation-dated series forward to when it became knowable."""
    out = series.copy()
    out.index = pd.DatetimeIndex(out.index) + pd.Timedelta(days=days)
    return out


def _align(state: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    return state.reindex(dates.union(state.index)).ffill().reindex(dates)


# --------------------------------------------------------------------------- #
# Ken French zone (1926+)
# --------------------------------------------------------------------------- #


def us_market(root: Path) -> pd.Series:
    """Cap-weighted US total-return index, daily since 1926-07-01."""
    factors = _read(root / "kenfrench" / "F-F_Research_Data_Factors_daily__daily.parquet")
    total = (factors["Mkt-RF"] + factors["RF"]) / 100.0
    return ((1.0 + total).cumprod() * 100.0).rename("us_market")


def vw_minus_ew(root: Path) -> pd.Series:
    """Breadth: cap-weighted daily return minus the mean size-decile equal-weighted one.

    Equal weight *per decile*, not per stock — a true per-stock equal weighting is
    dominated by micro-caps and measures something else. Note also what this axis
    is in factor terms: roughly the negative of SMB. Fisher's "the advance is all
    coming from a handful of mega-caps" is exactly that statement.
    """
    factors = _read(root / "kenfrench" / "F-F_Research_Data_Factors_daily__daily.parquet")
    vw = (factors["Mkt-RF"] + factors["RF"]) / 100.0
    deciles = _read(
        root
        / "kenfrench"
        / "Portfolios_Formed_on_ME_Daily__average_equal_weighted_returns_daily.parquet"
    )
    cols = ["Lo 10"] + [f"Dec {i}" for i in range(2, 10)] + ["Hi 10"]
    ew = deciles[[c for c in cols if c in deciles.columns]].mean(axis=1) / 100.0
    return (vw - ew.reindex(vw.index)).rename("vw_minus_ew")


def beme_deciles(root: Path) -> tuple[pd.Series, pd.Series]:
    """(growth BE/ME, value BE/ME), annual, shifted a full year for knowability.

    French forms these in June of year t from year t-1 book equity and December
    t-1 market equity, and stamps the file at year end. Rather than argue about
    which of those dates was actionable, shift a whole year — conservative, and
    on an axis that moves over decades it costs almost nothing.
    """
    beme = _read(
        root / "kenfrench" / "Portfolios_Formed_on_BE-ME__value_weight_average_of_be_me.parquet"
    )
    shifted = beme.copy()
    shifted.index = shifted.index + pd.DateOffset(years=1)
    return shifted["Lo 10"].rename("growth_beme"), shifted["Hi 10"].rename("value_beme")


# --------------------------------------------------------------------------- #
# Positioning zone (1987+ / 1990+)
# --------------------------------------------------------------------------- #


def aaii_consensus(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """Fisher's "consensus is unanimous", from the actual survey rather than a proxy."""
    frame = _read(root / "positioning" / "aaii_sentiment.parquet")
    return consensus_state(
        frame["bullish"], frame["bearish"], dates, min_periods=260, publication_lag_days=1
    ).rename("consensus")


def margin_leverage(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """FINRA margin debt growth at a historical extreme. Published ~3 weeks in arrears."""
    frame = _read(root / "positioning" / "finra_margin_debt.parquet")
    return leverage_state(
        frame["debit_balances_margin_musd"], dates, min_periods=60, publication_lag_days=30
    ).rename("leverage")


def ipo_supply(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """Fisher's first axis: IPO supply draining the market's marginal liquidity.

    **Lag choice, stated because it is a judgement.** Ritter republishes his file
    roughly annually, so the *archive* is stale by up to a year. But the quantity
    itself — how many companies floated last month — was public knowledge in real
    time; the file is our record of it, not the release of it. A one-month lag is
    used, which assumes real-time knowability of a publicly countable event. Under
    the vendor's own republication cadence this axis would be unusable for timing,
    and that would be an artefact of our archive rather than of the information.
    """
    frame = _read(root / "positioning" / "ritter_ipo_monthly.parquet")
    intensity = _lag(frame["n_ipos_gross"].rolling(12).sum(), 31)
    return _align(extremeness(intensity, min_periods=120), dates).rename("ipo_supply")


def tail_pricing(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """CBOE SKEW: what the options market charges for the left tail. Daily, no lag."""
    frame = _read(root / "positioning" / "cboe_skew.parquet")
    return _align(extremeness(frame["skew"], min_periods=MIN_HISTORY), dates).rename("tail_pricing")


def cape_valuation(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """Shiller CAPE at a historical extreme. Monthly since 1871, lagged two months.

    Shiller's monthly price is an average of daily closes, not a month-end print,
    so the series is not tradable at its own stamp; two months is the conservative
    reading of when the ratio was both published and settled.
    """
    frame = _read(root / "positioning" / "shiller_ie_data.parquet")
    price, earnings, cpi = frame["sp_comp_price"], frame["earnings"], frame["cpi"]
    real_price = price / cpi
    real_earnings = (earnings / cpi).rolling(120).mean()
    cape = _lag((real_price / real_earnings).dropna(), 60)
    return _align(extremeness(cape, min_periods=240), dates).rename("cape")


# --------------------------------------------------------------------------- #
# FRED zone — the rate, credit and money axes (Fisher T2 and B1/B2)
# --------------------------------------------------------------------------- #


def fred(root: Path, series_id: str) -> pd.Series:
    """One FRED series as a date-indexed float series."""
    frame = _read(root / "fred" / f"{series_id}.parquet")
    return frame["value"].astype("float64").dropna()


def us_term_spread(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """**Fisher's second top indicator**, and the one he trusted most.

    In January 2000 the US 10-year sat 1.185 percentage points *below* the
    1-year, and the UK curve was inverted too; he read that as a recession
    signal and it was right. The monthly Treasury constant-maturity series reach
    back to 1953 (bills to 1934), which is what lets this axis be scored on
    1957, 1962, 1966, 1973 and 1981 rather than only on the modern era.

    Depth is taken as the deepest inversion anywhere in the trailing 18 months,
    because the documented property of this signal is that it leads by quarters:
    the curve typically un-inverts before the recession actually starts, so a
    state that only reads "inverted today" would switch off just as the top
    arrives — the same defect that made the memoryless composite useless.

    Rates are published with essentially no lag and are never revised, so unlike
    the money and credit aggregates this axis needs no vintage handling.
    """
    # Short leg = 1-year, not the 3-month bill. This is a measurement choice with
    # consequences: on GS10-TB3MS the 1957 and 1960 inversions do not register at
    # all, while GS10-GS1 catches both (-0.09 and -0.45). Using the bill would
    # silently delete two of the earliest episodes from the sample and then let
    # the axis be blamed for missing them.
    long_yield = fred(root, "GS10")
    short_yield = fred(root, "GS1")
    return term_spread_state(long_yield, short_yield, dates, lookback_days=548).rename(
        "term_spread"
    )


def us_credit_stress(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """Baa-minus-Aaa corporate spread, widening. Monthly since 1919.

    Dalio's formulation of when a bubble actually breaks is "when someone needs
    cash", and corporate credit is where that shows first. The *change* is used
    rather than the level, per the literature's consistent finding that the level
    is coincident with the equity drawdown while the change leads it.
    """
    spread = (fred(root, "BAA") - fred(root, "AAA")).dropna()
    return credit_stress_state(spread, dates, change_window=6, min_periods=240).rename(
        "credit_stress"
    )


def us_real_money(root: Path, dates: pd.DatetimeIndex) -> pd.Series:
    """**Fisher's 2002 bottom signal**: M2 growth running above inflation.

    Both legs are heavily-revised monthly aggregates. The 30-day publication lag
    applied here removes the blatant look-ahead but does NOT make the series
    point-in-time — the honest upgrade is to route both through the ALFRED
    vintage adapter, and until that is done this axis should be read as
    indicative rather than as a clean out-of-sample result.
    """
    return liquidity_state(
        fred(root, "M2SL"), fred(root, "CPIAUCSL"), dates, publication_lag_days=30
    ).rename("real_money")


# --------------------------------------------------------------------------- #


def build_stack(root: Path, stack: str) -> tuple[pd.Series, CrisisComponents]:
    close = us_market(root)
    growth, value = beme_deciles(root)
    top: dict[str, pd.Series] = {
        "complacency": complacency_state(close),
        "acceleration": acceleration_state(close),
        "fragility": fragility_state(close),
        "concentration": concentration_state(
            vw_minus_ew(root), pd.Series(0.0, index=close.index), close.index
        ),
        # BE/ME is book-per-price, so the growth-over-value *valuation* ratio is
        # value_beme / growth_beme — inverted relative to the raw column names.
        "valuation_spread": valuation_spread_state(value, growth, close.index, min_periods=20),
    }
    bottom: dict[str, pd.Series] = {
        "oversold": oversold_state(close),
        "dd_maturity": drawdown_maturity_state(close),
    }
    if stack == "full":
        top |= {
            "consensus": aaii_consensus(root, close.index),
            "leverage": margin_leverage(root, close.index),
            "ipo_supply": ipo_supply(root, close.index),
            "tail_pricing": tail_pricing(root, close.index),
            "cape": cape_valuation(root, close.index),
        }
    if stack in {"macro", "full"}:
        top["term_spread"] = us_term_spread(root, close.index)
        top["credit_stress"] = us_credit_stress(root, close.index)
        bottom["real_money"] = us_real_money(root, close.index)
    if stack not in {"french", "full", "macro"}:
        raise ValueError("stack must be 'french', 'macro' or 'full'")
    return close, CrisisComponents(top=top, bottom=bottom)


def warm_start(components: CrisisComponents, dates: pd.DatetimeIndex) -> pd.Timestamp:
    """First date on which every axis is observable.

    Scoring before this point compares warmup lengths, not signals: a 200-day
    moving average is ready in 1927 while an expanding percentile over annual
    valuation data is not ready until the 1950s, and a sample-wide max drawdown
    dominated by 1929 would simply award the win to whichever rule warmed up
    first.
    """
    frame = components.frame(dates)
    firsts = [frame[c].first_valid_index() for c in frame.columns]
    return max(f for f in firsts if f is not None)
