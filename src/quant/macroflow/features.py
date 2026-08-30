"""Liquidity / flow feature panel — pure pandas, causal, PIT-aligned by catalog lags.

Every feature is a *change* or a trailing z-score of a level, never a raw level: levels
(M2, Fed assets) trend for decades and would let any model "predict" with the calendar.
Windows are in trading days; monthly series reach the daily grid as PIT step functions
(visible ``pub_lag_bdays`` after the reference date, then forward-filled), so a 63-day
log change of a step function is the change between the two most recent visible prints.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.data.macro.catalog import pub_lags
from quant.data.macro.ingest import macro_panel, macro_pit_panel
from quant.data.macro.store import MacroStore
from quant.macro.indicators import rolling_z

# Catalog ids the feature builder consumes (levels). Order is documentation only.
FEATURE_IDS: list[str] = [
    # Fed plumbing
    "FED_WALCL",
    "US_TGA",
    "FED_RRP",
    "FED_RESERVES",
    # money supply (levels, local units) + FX for USD conversion
    "M2_US",
    "M1_US",
    "M2_EA",
    "M2_JP",
    "M2_CN",
    "M1_CN",
    "EURUSD",
    "USDJPY",
    "USDCNY",
    # central banks / funding
    "ECB_ASSETS",
    "BOJ_ASSETS",
    "SOFR",
    "EFFR",
    "IORB",
    # rates / credit / vol
    "UST10Y",
    "UST2Y",
    "UST3M",
    "MOVE",
    "VIX",
    "VVIX",
    "VIX3M",
    "HYG",
    "LQD",
    "HY_OAS",
    # dollar
    "DXY",
    # crypto liquidity
    "STABLECOIN_MCAP",
    "OKX_BTC_OI_USD",
    "DVOL_BTC",
    "BTC",
    # prediction market
    "PM_FED_CUT_NEXT",
]

_Z = 252


def load_levels(
    ids: list[str],
    start: datetime | str = "1999-01-01",
    end: datetime | None = None,
    *,
    store: MacroStore | None = None,
    offline: bool = True,
) -> pd.DataFrame:
    """Wide ``date x id`` level panel from the committed macro store (zero-network by default)."""
    start_dt = (
        datetime.fromisoformat(start).replace(tzinfo=UTC) if isinstance(start, str) else start
    )
    store = store or MacroStore(root="market_data/macro")
    return macro_panel(ids, start_dt, end or datetime.now(tz=UTC), store=store, offline=offline)


def trading_grid(levels: pd.DataFrame, anchor: str = "SPX") -> pd.DatetimeIndex:
    """Daily grid = the anchor price series' observed dates (US trading days)."""
    col = anchor if anchor in levels.columns else levels.columns[0]
    return pd.DatetimeIndex(levels[col].dropna().index)


def pit_levels(levels: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """PIT-align every level onto the grid with its catalog publication lag."""
    return macro_pit_panel(levels, dates, lags=pub_lags([str(c) for c in levels.columns]))


def _logchg(s: pd.Series, n: int) -> pd.Series:
    return np.log(s.replace(0.0, np.nan)) - np.log(s.replace(0.0, np.nan)).shift(n)


def _diff(s: pd.Series, n: int) -> pd.Series:
    return s - s.shift(n)


def _col(p: pd.DataFrame, name: str) -> pd.Series:
    return p[name] if name in p.columns else pd.Series(np.nan, index=p.index, dtype=float)


def build_features(levels: pd.DataFrame, dates: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """``dates x feature`` panel. Input = raw levels (``load_levels``); PIT lag applied here."""
    dates = dates if dates is not None else trading_grid(levels)
    p = pit_levels(levels, dates)
    f: dict[str, pd.Series] = {}

    # --- US net liquidity = Fed assets - TGA - RRP (H.4.1 $mn; RRP is $bn) -------------
    walcl, tga = _col(p, "FED_WALCL"), _col(p, "US_TGA")
    rrp = _col(p, "FED_RRP") * 1_000.0
    netliq = walcl - tga - rrp
    f["netliq_chg_21"] = _logchg(netliq, 21)
    f["netliq_chg_63"] = _logchg(netliq, 63)
    f["netliq_z"] = rolling_z(_logchg(netliq, 21), _Z)
    f["reserves_chg_63"] = _logchg(_col(p, "FED_RESERVES"), 63)
    f["tga_chg_21"] = _diff(tga, 21) / walcl
    f["rrp_chg_21"] = _diff(rrp, 21) / walcl
    f["fed_assets_chg_63"] = _logchg(walcl, 63)

    # --- global M2 in USD --------------------------------------------------------------
    m2_us = _col(p, "M2_US")  # $bn
    m2_ea = _col(p, "M2_EA") / 1_000.0 * _col(p, "EURUSD")  # EUR mn -> bn, to USD
    m2_jp = _col(p, "M2_JP") / 1_000.0 / _col(p, "USDJPY")  # JPY mn -> bn, to USD
    m2_cn = _col(p, "M2_CN") / 10.0 / _col(p, "USDCNY")  # CNY 100mn -> bn, to USD
    g_m2 = pd.concat([m2_us, m2_ea, m2_jp, m2_cn], axis=1).sum(axis=1, min_count=2)
    f["gm2_chg_63"] = _logchg(g_m2, 63)
    f["gm2_chg_252"] = _logchg(g_m2, 252)
    f["gm2_accel"] = _logchg(g_m2, 63) - _logchg(g_m2, 63).shift(63)
    f["m2_us_chg_252"] = _logchg(m2_us, 252)
    f["m1_us_chg_63"] = _logchg(_col(p, "M1_US"), 63)
    f["m2_cn_chg_252"] = _logchg(_col(p, "M2_CN"), 252)
    f["m1m2_cn_gap"] = _logchg(_col(p, "M1_CN"), 252) - _logchg(_col(p, "M2_CN"), 252)
    f["ecb_assets_chg_63"] = _logchg(_col(p, "ECB_ASSETS"), 63)
    f["boj_assets_chg_63"] = _logchg(_col(p, "BOJ_ASSETS"), 63)

    # --- funding stress ------------------------------------------------------------------
    f["sofr_iorb"] = _col(p, "SOFR") - _col(p, "IORB")
    f["effr_iorb"] = _col(p, "EFFR") - _col(p, "IORB")
    f["sofr_chg_21"] = _diff(_col(p, "SOFR"), 21)

    # --- rates / credit / vol --------------------------------------------------------------
    f["term_spread"] = _col(p, "UST10Y") - _col(p, "UST2Y")
    f["term_spread_chg_21"] = _diff(f["term_spread"], 21)
    f["ust10y_chg_21"] = _diff(_col(p, "UST10Y"), 21)
    f["move_z"] = rolling_z(_col(p, "MOVE"), _Z)
    f["vix_z"] = rolling_z(_col(p, "VIX"), _Z)
    f["vvix_vix"] = _col(p, "VVIX") / _col(p, "VIX")
    f["vix_term"] = _col(p, "VIX3M") / _col(p, "VIX")
    credit = np.log(_col(p, "HYG") / _col(p, "LQD"))
    f["credit_chg_21"] = _diff(credit, 21)
    f["credit_z"] = rolling_z(credit, _Z)
    f["hy_oas_chg_21"] = _diff(_col(p, "HY_OAS"), 21)

    # --- dollar ----------------------------------------------------------------------------
    f["dxy_chg_21"] = _logchg(_col(p, "DXY"), 21)
    f["dxy_z"] = rolling_z(_col(p, "DXY"), _Z)

    # --- crypto liquidity ------------------------------------------------------------------
    f["stable_chg_30"] = _logchg(_col(p, "STABLECOIN_MCAP"), 30)
    f["stable_chg_90"] = _logchg(_col(p, "STABLECOIN_MCAP"), 90)
    f["okx_oi_chg_30"] = _logchg(_col(p, "OKX_BTC_OI_USD"), 30)
    f["dvol_z"] = rolling_z(_col(p, "DVOL_BTC"), _Z)
    f["btc_mom_63"] = _logchg(_col(p, "BTC"), 63)

    # --- prediction market -----------------------------------------------------------------
    f["pm_cut_next"] = _col(p, "PM_FED_CUT_NEXT")
    f["pm_cut_chg_5"] = _diff(_col(p, "PM_FED_CUT_NEXT"), 5)

    out = pd.DataFrame(f, index=dates).replace([np.inf, -np.inf], np.nan)
    return out.astype(float)


FEATURE_GROUPS: dict[str, list[str]] = {
    "liquidity": [
        "netliq_chg_21",
        "netliq_chg_63",
        "netliq_z",
        "reserves_chg_63",
        "tga_chg_21",
        "rrp_chg_21",
        "fed_assets_chg_63",
        "ecb_assets_chg_63",
        "boj_assets_chg_63",
    ],
    "money": [
        "gm2_chg_63",
        "gm2_chg_252",
        "gm2_accel",
        "m2_us_chg_252",
        "m1_us_chg_63",
        "m2_cn_chg_252",
        "m1m2_cn_gap",
    ],
    "funding": ["sofr_iorb", "effr_iorb", "sofr_chg_21"],
    "rates_credit_vol": [
        "term_spread",
        "term_spread_chg_21",
        "ust10y_chg_21",
        "move_z",
        "vix_z",
        "vvix_vix",
        "vix_term",
        "credit_chg_21",
        "credit_z",
        "hy_oas_chg_21",
    ],
    "dollar": ["dxy_chg_21", "dxy_z"],
    "crypto": ["stable_chg_30", "stable_chg_90", "okx_oi_chg_30", "dvol_z", "btc_mom_63"],
    "prediction": ["pm_cut_next", "pm_cut_chg_5"],
}
