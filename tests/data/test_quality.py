"""Tests for the data-quality / bias audit module."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.quality import (
    Check,
    DataQualityError,
    Severity,
    audit_bars,
    audit_universe,
    min_detectable_sharpe,
)


def _bars_from_close(idx: pd.DatetimeIndex, close: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": np.full(len(close), 1e6),
        }
    )


def _clean(years: float = 6.0, start: str = "2018-01-01", seed: int = 0) -> pd.DataFrame:
    n = int(years * 252)
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, n))
    return _bars_from_close(idx, close)


def test_clean_bars_all_ok() -> None:
    rep = audit_bars(_clean(6))  # symbol=None → calendar check skipped
    assert rep.ok
    assert rep.worst is Severity.OK


def test_empty_fails() -> None:
    rep = audit_bars(pd.DataFrame())
    assert not rep.ok
    assert rep.checks[0].name == "schema"


def test_missing_column_fails() -> None:
    df = _clean(6).drop(columns=["volume"])
    rep = audit_bars(df)
    assert not rep.ok


def test_ohlc_violation_fails() -> None:
    df = _clean(6)
    df.loc[df.index[10], "high"] = df.loc[df.index[10], "low"] - 1.0  # high < low
    rep = audit_bars(df)
    assert not rep.ok
    ohlc = next(c for c in rep.checks if c.name == "ohlc_sanity")
    assert ohlc.severity is Severity.FAIL


def test_constant_series_fails() -> None:
    idx = pd.bdate_range("2018-01-01", periods=1000, tz="UTC")
    rep = audit_bars(_bars_from_close(idx, np.full(1000, 100.0)))
    assert not rep.ok
    assert any(c.name == "constant_series" and c.severity is Severity.FAIL for c in rep.checks)


def test_short_sample_fails_and_raises() -> None:
    rep = audit_bars(_clean(1.0))  # ~1 year
    sample = next(c for c in rep.checks if c.name == "sample_size")
    assert sample.severity is Severity.FAIL
    assert not rep.ok
    with pytest.raises(DataQualityError):
        rep.raise_if_failed()


def test_outlier_returns_warn() -> None:
    df = _clean(6)
    # double one close vs its neighbor → |log-return| ≈ 0.69 > 0.5
    df.loc[df.index[500], ["open", "close"]] = df.loc[df.index[499], "close"] * 2.0
    df.loc[df.index[500], "high"] = df.loc[df.index[500], "close"] * 1.005
    df.loc[df.index[500], "low"] = df.loc[df.index[500], "close"] * 0.995
    rep = audit_bars(df)
    out = next(c for c in rep.checks if c.name == "outliers")
    assert out.severity is Severity.WARN
    assert out.detail["n_outliers"] >= 1


def test_staleness_warn() -> None:
    idx = pd.bdate_range("2018-01-01", periods=1500, tz="UTC")
    rng = np.random.default_rng(1)
    close = 100 * np.cumprod(1 + rng.normal(0, 0.01, 1500))
    close[200:210] = close[199]  # 11 identical consecutive closes
    rep = audit_bars(_bars_from_close(idx, close))
    stale = next(c for c in rep.checks if c.name == "staleness")
    assert stale.severity is Severity.WARN


def test_truncated_source_warn() -> None:
    # 13y history that stops in ~2017 — the vijinho/sp500-ends-2018 failure mode
    rep = audit_bars(_clean(years=13, start="2005-01-01"))
    fresh = next(c for c in rep.checks if c.name == "freshness_regimes")
    assert fresh.severity is Severity.WARN
    assert "GFC-2008" in fresh.detail["stress_regimes_covered"]


def test_basis_mismatch_fails() -> None:
    """qs-3qyx: ``open`` raw as-traded vs ``close`` on a shrinking total-return-adjustment
    basis (the exact SPY/QQQ/IWM/DIA ``.baseline_cache`` failure mode) must FAIL, not warn."""
    idx = pd.bdate_range("2018-01-01", periods=1500, tz="UTC")
    rng = np.random.default_rng(2)
    raw_close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, 1500))
    # adjustment factor decaying from 0.85 (oldest bars, most future dividends folded in) to
    # 1.0 (most recent bar, ~nothing left to fold in) — the total-return-adjustment shape.
    factor = np.linspace(0.85, 1.0, 1500)
    adjusted_close = raw_close * factor
    open_ = np.empty(1500)
    open_[0] = raw_close[0]
    open_[1:] = raw_close[:-1] * (1 + rng.normal(0.0, 0.001, 1499))  # raw open, tiny real gap
    df = pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": np.maximum(open_, adjusted_close) * 1.002,
            "low": np.minimum(open_, adjusted_close) * 0.998,
            "close": adjusted_close,
            "volume": np.full(1500, 1e6),
        }
    )
    rep = audit_bars(df)
    basis = next(c for c in rep.checks if c.name == "ohlc_basis_consistency")
    assert basis.severity is Severity.FAIL
    assert not rep.ok
    assert basis.detail["median_overnight_return"] > 0.005


def test_basis_consistent_small_overnight_drift_ok() -> None:
    """A genuine, small, SAME-basis overnight premium (~4bps/day, orders of magnitude below
    the qs-3qyx phantom-dividend bug) must not trip the basis-consistency gate."""
    idx = pd.bdate_range("2018-01-01", periods=1500, tz="UTC")
    rng = np.random.default_rng(3)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, 1500))
    open_ = np.empty(1500)
    open_[0] = close[0]
    open_[1:] = close[:-1] * (1 + rng.normal(0.0004, 0.001, 1499))
    df = pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": np.maximum(open_, close) * 1.002,
            "low": np.minimum(open_, close) * 0.998,
            "close": close,
            "volume": np.full(1500, 1e6),
        }
    )
    rep = audit_bars(df)
    basis = next(c for c in rep.checks if c.name == "ohlc_basis_consistency")
    assert basis.severity is Severity.OK


def test_min_detectable_sharpe() -> None:
    assert min_detectable_sharpe(4.0) == pytest.approx(1.96 / 2.0, rel=1e-6)
    assert min_detectable_sharpe(0.0) == float("inf")


def test_report_to_dict_and_format() -> None:
    rep = audit_bars(_clean(6), symbol=Symbol.parse("us.stock.SPY"))
    d = rep.to_dict()
    assert d["symbol"] == "us.stock.SPY"
    assert d["ok"] is True
    assert isinstance(d["checks"], list)
    assert "SPY" in rep.format()


def test_calendar_gaps_detects_missing_session() -> None:
    import exchange_calendars as ec

    cal = ec.get_calendar("XNYS")
    sessions = cal.sessions_in_range("2020-01-01", "2022-01-01")
    idx = pd.DatetimeIndex(sessions).tz_localize("UTC")
    close = 100 + np.arange(len(idx), dtype=float)
    df = _bars_from_close(idx, close)
    sym = Symbol.parse("us.stock.AAPL")

    clean = next(c for c in audit_bars(df, symbol=sym).checks if c.name == "calendar_gaps")
    assert clean.severity is Severity.OK

    # punch out 30 sessions → missing-session WARN
    holed = df.iloc[:-30]
    holed = pd.concat([df.iloc[:100], df.iloc[130:]]).reset_index(drop=True)
    rep = next(c for c in audit_bars(holed, symbol=sym).checks if c.name == "calendar_gaps")
    assert rep.severity is Severity.WARN

    # keep only every other session → ~50% missing → egregiously broken → FAIL
    egregious = df.iloc[::2].reset_index(drop=True)
    bad = next(c for c in audit_bars(egregious, symbol=sym).checks if c.name == "calendar_gaps")
    assert bad.severity is Severity.FAIL


def test_audit_universe_flags_small_and_survivorship() -> None:
    frames = {
        "us.stock.AAPL": _clean(6, seed=1),
        "us.stock.MSFT": _clean(6, seed=2),
    }
    reports, universe = audit_universe(frames)
    assert len(reports) == 2
    assert any(c.name == "universe_size" and c.severity is Severity.WARN for c in universe)
    assert any(c.name == "survivorship" and c.severity is Severity.WARN for c in universe)


# --------------------------------------------------------------- qs-ip49: ccxt exchange whitelist


def _ccxt_check(df: pd.DataFrame, *, exchange: str, weight_bearing: bool = False) -> Check:
    rep = audit_bars(df, source="ccxt", exchange=exchange, weight_bearing=weight_bearing)
    return next(c for c in rep.checks if c.name == "ccxt_exchange_verified")


def test_no_ccxt_check_when_source_is_not_ccxt() -> None:
    """The overwhelming majority of audit_bars callers are not crypto — no source= at all (the
    default) must not carry a permanently-inapplicable ccxt check."""
    df = _clean(2)
    rep = audit_bars(df)
    assert not any(c.name == "ccxt_exchange_verified" for c in rep.checks)
    rep_other_source = audit_bars(df, source="eodhd", exchange="anything")
    assert not any(c.name == "ccxt_exchange_verified" for c in rep_other_source.checks)


def test_no_ccxt_check_when_exchange_is_missing() -> None:
    """source='ccxt' with no exchange identity has nothing to check against the whitelist —
    a caller gap, not a data-quality finding."""
    rep = audit_bars(_clean(2), source="ccxt")
    assert not any(c.name == "ccxt_exchange_verified" for c in rep.checks)


def test_whitelisted_ccxt_exchange_is_ok() -> None:
    """okx (qs-3jxz's live-probed exchange) is in the whitelist -- OK regardless of
    weight_bearing, since it is empirically verified, not merely trusted."""
    df = _clean(2)
    assert _ccxt_check(df, exchange="okx", weight_bearing=False).severity is Severity.OK
    assert _ccxt_check(df, exchange="okx", weight_bearing=True).severity is Severity.OK


def test_unverified_ccxt_exchange_warns_on_exploration_path() -> None:
    """weight_bearing=False (the default -- research/ad-hoc reads) downgrades an unwhitelisted
    exchange to WARN, not a hard reject: exploring data whose ts semantics are merely unchecked
    is a materially lower bar than putting real money behind it."""
    check = _ccxt_check(_clean(2), exchange="binance", weight_bearing=False)
    assert check.severity is Severity.WARN
    assert "binance" in check.message


def test_unverified_ccxt_exchange_fails_on_weight_bearing_path() -> None:
    """weight_bearing=True (a caller building/promoting a real book) FAILs an unwhitelisted
    exchange outright -- unverified ccxt candle-timestamp semantics must not silently reach a
    live decision (qs-ip49, following up qs-3jxz's #599 recommendation)."""
    df = _clean(2)
    check = _ccxt_check(df, exchange="binance", weight_bearing=True)
    assert check.severity is Severity.FAIL
    rep = audit_bars(df, source="ccxt", exchange="binance", weight_bearing=True)
    with pytest.raises(DataQualityError):
        rep.raise_if_failed()


# --------------------------------------------------------------- quote bounce (qs-m8ez)


def _bouncing(n: int = 800, amp: float = 0.004, seed: int = 7) -> pd.DataFrame:
    """A random walk whose prints alternate between a bid and an offer.

    This is the shape of an EODHD synthetic cross: a true level plus an alternating
    half-spread. Successive returns are then mechanically negatively correlated, which any
    mean-reversion model reads as a tradeable edge."""
    idx = pd.bdate_range("2018-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    level = 100 * np.cumprod(1 + rng.normal(0.0, 0.004, n))
    side = np.where(np.arange(n) % 2 == 0, 1.0, -1.0)
    return _bars_from_close(idx, level * (1 + amp * side))


def test_quote_bounce_ok_on_clean_series() -> None:
    rep = audit_bars(_clean(6))
    check = next(c for c in rep.checks if c.name == "quote_bounce")
    assert check.severity is Severity.OK


def test_quote_bounce_warns_but_never_fails_on_autocorrelation_alone() -> None:
    """The statistic cannot separate a real reversal regime from a noisy feed.

    SPY's own daily bars read -0.1355 over 8 years and that is the documented post-2000 US
    index reversal, not a defect. A check that FAILed on this number would block the most
    liquid instrument in the world — so it warns, names the ambiguity, and says what
    resolves it (a second source, or the measured spread)."""
    for weight_bearing in (False, True):
        rep = audit_bars(_bouncing(), weight_bearing=weight_bearing)
        check = next(c for c in rep.checks if c.name == "quote_bounce")
        assert check.severity is Severity.WARN, weight_bearing
        assert check.detail["lag1_autocorr"] < -0.10
        assert "second source" in check.message
        assert rep.ok


def test_weekend_prints_do_fail_when_weight_bearing() -> None:
    """A Sunday close for a 24x5 instrument is a calendar fact, not an inference — the one
    unambiguous tell, so the one that is allowed to stop a book."""
    idx = pd.date_range("2018-01-01", periods=700, freq="D", tz="UTC")  # includes weekends
    rng = np.random.default_rng(3)
    close = 100 * np.cumprod(1 + rng.normal(0.0, 0.004, 700))
    bars = _bars_from_close(idx, close)
    explore = next(c for c in audit_bars(bars).checks if c.name == "quote_bounce")
    assert explore.severity is Severity.WARN
    rep = audit_bars(bars, weight_bearing=True)
    check = next(c for c in rep.checks if c.name == "quote_bounce")
    assert check.severity is Severity.FAIL
    with pytest.raises(DataQualityError, match="quote_bounce"):
        rep.raise_if_failed()


def test_quote_bounce_reports_weekday_only_autocorr_when_weekends_present() -> None:
    """Reporting the weekday-only figure alongside says whether the weekend rows ARE the
    artifact. Measured on the real archive: GBPUSD -0.0263 all-rows -> +0.0015 weekday-only
    (weekend prints were the whole thing), while EURUSD -0.1285 -> -0.1315 (they were not)."""
    n = 700
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(3)
    close = 100 * np.cumprod(1 + rng.normal(0.0, 0.004, n))
    rep = audit_bars(_bars_from_close(idx, close))
    check = next(c for c in rep.checks if c.name == "quote_bounce")
    assert check.detail["weekend_row_share"] > 0.25
    assert "lag1_autocorr_weekday" in check.detail


def test_quote_bounce_skipped_for_intraday_weekend_rule() -> None:
    """The weekend rule is a daily-bar rule; a 1-minute series legitimately has no such
    structure to check, so the weekend detail is simply absent."""
    idx = pd.date_range("2024-01-02", periods=600, freq="1min", tz="UTC")
    rng = np.random.default_rng(1)
    close = 100 * np.cumprod(1 + rng.normal(0.0, 0.0002, 600))
    rep = audit_bars(_bars_from_close(idx, close), timeframe="1min")
    check = next(c for c in rep.checks if c.name == "quote_bounce")
    assert "weekend_row_share" not in check.detail
