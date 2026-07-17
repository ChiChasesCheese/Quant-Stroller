"""quant.data.smallcap — the US small-cap / micro-cap survivorship-free research universe.

Small-cap membership can't use market cap (the EODHD $29.99 symbol list carries no cap/sector
field), so it is defined *dynamically* from causal ADV: exchange-listed common stock (OTC junk
dropped), minus the current S&P 500 members, floored to a tradeable ADV/price, then the least-
liquid bucket. Every one of those inputs is lagged (``shift(1)``) so a name's own current-bar
volume can never make it a member today. These tests pin the no-look-ahead contract and the
survivorship property (delisted names present, terminating early) on synthetic data — no network.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.raw import raw_symbol_records
from quant.data.smallcap import (
    LISTED_EXCHANGES,
    real_sessions,
    smallcap_membership,
    smallcap_ohlcv_panels,
    us_listed_common_stock,
)
from quant.data.universe import SP500Universe


def _write_lists(root: Path, active: list[dict[str, str]], delisted: list[dict[str, str]]) -> None:
    lists = root / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True, exist_ok=True)
    (lists / "US.json").write_text(json.dumps(active))
    (lists / "US_delisted.json").write_text(json.dumps(delisted))


def _write_bars(
    root: Path, code: str, dates: pd.DatetimeIndex, price: float, volume: float
) -> None:
    eod = root / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True, exist_ok=True)
    px = np.linspace(price, price * 1.1, len(dates))
    pd.DataFrame(
        {
            "date": [d.date().isoformat() for d in dates],
            "open": px,
            "high": px * 1.01,
            "low": px * 0.99,
            "close": px,
            "adjusted_close": px,
            "volume": [volume] * len(dates),
        }
    ).to_parquet(eod / f"{code}.parquet", index=False)


# --------------------------------------------------------------------------- enumeration


def test_us_listed_common_stock_drops_otc_and_funds_keeps_delisted(tmp_path: Path) -> None:
    _write_lists(
        tmp_path,
        active=[
            {"Code": "SURV", "Type": "Common Stock", "Exchange": "NASDAQ"},
            {"Code": "BIGCO", "Type": "Common Stock", "Exchange": "NYSE"},
            {"Code": "JUNK", "Type": "Common Stock", "Exchange": "PINK"},
            {"Code": "OTCJUNK", "Type": "Common Stock", "Exchange": "NMFQS"},
            {"Code": "AFUND", "Type": "ETF", "Exchange": "NASDAQ"},
        ],
        delisted=[{"Code": "DEAD", "Type": "Common Stock", "Exchange": "NYSE"}],
    )
    codes = us_listed_common_stock(root=tmp_path)
    assert codes == ["BIGCO", "DEAD", "SURV"]  # OTC + fund dropped, delisted merged, sorted
    # dropping delisted is opt-out (survivorship guard: default merges them)
    assert us_listed_common_stock(root=tmp_path, include_delisted=False) == ["BIGCO", "SURV"]
    assert set(LISTED_EXCHANGES) >= {"NASDAQ", "NYSE", "NYSE ARCA", "BATS", "AMEX"}


def test_raw_symbol_records_exposes_exchange(tmp_path: Path) -> None:
    _write_lists(
        tmp_path,
        active=[{"Code": "SURV", "Type": "Common Stock", "Exchange": "NASDAQ"}],
        delisted=[{"Code": "DEAD", "Type": "Common Stock", "Exchange": "NYSE"}],
    )
    rows = raw_symbol_records("US", root=tmp_path)
    by_code = {r["Code"]: r for r in rows}
    assert by_code["SURV"]["Exchange"] == "NASDAQ"
    assert by_code["DEAD"]["Exchange"] == "NYSE"


# --------------------------------------------------------------------------- membership


def _panel(
    codes: list[str], dates: pd.DatetimeIndex, values: dict[str, list[float]]
) -> pd.DataFrame:
    return pd.DataFrame({c: values[c] for c in codes}, index=dates)


def test_membership_excludes_current_sp500_members() -> None:
    dates = pd.bdate_range("2020-01-01", periods=6, tz="UTC")
    close = _panel(["AAA", "BBB"], dates, {"AAA": [10.0] * 6, "BBB": [10.0] * 6})
    volume = _panel(["AAA", "BBB"], dates, {"AAA": [1e5] * 6, "BBB": [1e5] * 6})
    sp500 = pd.DataFrame(
        {"AAA": [True] * 6, "BBB": [False] * 6}, index=dates
    )  # AAA is a big-cap index member throughout
    mem = smallcap_membership(
        close, volume, sp500, adv_window=1, adv_floor=1.0, price_floor=1.0, bottom_frac=1.0
    )
    assert not mem["AAA"].any(), "an S&P 500 member is not small-cap and must never be included"
    assert mem["BBB"].iloc[2:].any(), "the non-member small name should be selected"


def test_membership_adv_uses_lagged_volume_not_current_bar() -> None:
    dates = pd.bdate_range("2020-01-01", periods=6, tz="UTC")
    # volume is zero until day 4, then a spike. With a same-bar ADV, day 4 would qualify;
    # a lagged ADV only qualifies day 5 (the spike is only *known* the next session).
    close = _panel(["X"], dates, {"X": [10.0] * 6})
    volume = _panel(["X"], dates, {"X": [0.0, 0.0, 0.0, 0.0, 1e6, 1e6]})
    sp500 = pd.DataFrame({"X": [False] * 6}, index=dates)
    mem = smallcap_membership(
        close, volume, sp500, adv_window=1, adv_floor=1.0, price_floor=1.0, bottom_frac=1.0
    )
    assert not mem["X"].iloc[4], "current-bar volume must not make a name tradeable today"
    assert mem["X"].iloc[5], "the spike becomes actionable only on the following bar (lagged)"


def test_membership_changes_day_to_day_as_liquidity_crosses_floor() -> None:
    dates = pd.bdate_range("2020-01-01", periods=6, tz="UTC")
    # dollar volume ramps across the ADV floor mid-panel -> membership flips False->True
    close = _panel(["R"], dates, {"R": [10.0] * 6})
    volume = _panel(["R"], dates, {"R": [1.0, 1.0, 1.0, 1e6, 1e6, 1e6]})
    sp500 = pd.DataFrame({"R": [False] * 6}, index=dates)
    mem = smallcap_membership(
        close, volume, sp500, adv_window=2, adv_floor=1e6, price_floor=1.0, bottom_frac=1.0
    )
    assert not mem["R"].iloc[1], "illiquid early -> excluded"
    assert mem["R"].iloc[-1], "liquid enough later -> included"
    assert mem["R"].iloc[1] != mem["R"].iloc[-1], "membership must be able to change over time"


def test_membership_keeps_least_liquid_bucket() -> None:
    dates = pd.bdate_range("2020-01-01", periods=6, tz="UTC")
    # three eligible non-members; the most-liquid (LARGE) is dropped by the bottom bucket
    close = _panel(["SM", "MD", "LG"], dates, {c: [10.0] * 6 for c in ("SM", "MD", "LG")})
    volume = _panel(
        ["SM", "MD", "LG"],
        dates,
        {"SM": [1e4] * 6, "MD": [1e5] * 6, "LG": [1e8] * 6},
    )
    sp500 = pd.DataFrame({c: [False] * 6 for c in ("SM", "MD", "LG")}, index=dates)
    mem = smallcap_membership(
        close, volume, sp500, adv_window=1, adv_floor=1.0, price_floor=1.0, bottom_frac=0.5
    )
    last = mem.iloc[-1]
    assert bool(last["SM"]) and not bool(last["LG"]), "small stays, the most-liquid is dropped"


def test_real_sessions_drops_off_calendar_junk_dates() -> None:
    # 5 real sessions where a big cross-section trades, + 1 stray weekend date where 1 name prints
    real = pd.bdate_range("2020-01-06", periods=5, tz="UTC")
    junk = pd.Timestamp("2020-01-11", tz="UTC")  # a Saturday, from one malformed parquet
    idx = real.append(pd.DatetimeIndex([junk])).sort_values()
    close = pd.DataFrame({f"N{i}": [10.0] * 5 + [float("nan")] for i in range(50)}, index=idx)
    close.loc[junk, "N0"] = 10.0  # only one name "trades" on the junk date
    sessions = real_sessions(close)
    assert junk not in sessions, "an off-calendar date with a tiny cross-section must be dropped"
    assert set(real) <= set(sessions)


# --------------------------------------------------------------------------- panel (survivorship)


def test_ohlcv_panels_hold_delisted_names_that_terminate_early(tmp_path: Path) -> None:
    full = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    early = full[:15]  # DEAD delists after 15 sessions
    _write_lists(
        tmp_path,
        active=[
            {"Code": "SURV", "Type": "Common Stock", "Exchange": "NASDAQ"},
            {"Code": "MEGA", "Type": "Common Stock", "Exchange": "NYSE"},
            {"Code": "JUNK", "Type": "Common Stock", "Exchange": "PINK"},
        ],
        delisted=[{"Code": "DEAD", "Type": "Common Stock", "Exchange": "NYSE"}],
    )
    _write_bars(tmp_path, "SURV", full, price=5.0, volume=1e4)
    _write_bars(tmp_path, "MEGA", full, price=200.0, volume=1e7)
    _write_bars(tmp_path, "JUNK", full, price=2.0, volume=50.0)
    _write_bars(tmp_path, "DEAD", early, price=6.0, volume=1e4)

    # MEGA is an S&P 500 member the whole window (must be excluded from small-cap membership)
    csv = tmp_path / "sp500.csv"
    csv.write_text("ticker,start_date,end_date\nMEGA,2019-01-01,\n")
    sp500 = SP500Universe(path=csv)

    panels = smallcap_ohlcv_panels(
        full.min().to_pydatetime(),
        full.max().to_pydatetime(),
        root=tmp_path,
        sp500=sp500,
        adv_window=3,
        adv_floor=1.0,
        price_floor=1.0,
        bottom_frac=1.0,
    )
    close = panels["close"]
    assert "JUNK" not in close.columns, "deep-OTC junk never enters the universe"
    assert "MEGA" not in close.columns, "current S&P 500 members are excluded"
    assert {"SURV", "DEAD"} <= set(close.columns)
    # survivorship-free: the delisted name is held while alive, then terminates early
    surv_last = close["SURV"].last_valid_index()
    dead_last = close["DEAD"].last_valid_index()
    assert dead_last is not None and surv_last is not None
    assert dead_last < surv_last, "the delisted series must terminate before the survivor's"
