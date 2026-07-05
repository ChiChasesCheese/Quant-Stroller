"""Tests for the store-wide data-health layer (cross-source / drift / PIT / report)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.health import (
    check_schema_drift,
    cross_source_reconcile,
    detect_scale_break,
    health_report,
    pit_violations,
)
from quant.data.quality import Severity
from quant.data.storage.csv_store import CsvBarStore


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


def _random_bars(n: int = 500, start: str = "2020-01-01", seed: int = 0) -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, n))
    return _bars_from_close(idx, close)


# ------------------------------------------------------- cross_source_reconcile


def test_identical_sources_reconcile_as_pass() -> None:
    a = _random_bars()
    rep = cross_source_reconcile(a, a.copy())
    assert rep.verdict is Severity.OK
    assert rep.n_overlap == len(a) - 1  # return observations, not bars
    assert rep.n_divergent == 0
    assert rep.correlation > 0.999


def test_ex_div_only_divergence_in_one_source_is_flagged() -> None:
    # Source B is dividend-adjusted, source A is not: identical except a ~2%
    # return divergence on each quarterly ex-div date. Price levels barely differ;
    # only the return comparison exposes the adjustment-policy mismatch.
    a = _random_bars()
    b = a.copy()
    exdiv_rows = [100, 163, 226, 289]  # four "quarterly" ex-div bars
    for i in exdiv_rows:
        b.loc[b.index[i:], "close"] = b.loc[b.index[i:], "close"] * 0.98
    rep = cross_source_reconcile(a, b)
    assert rep.verdict is Severity.FAIL  # >= 3 divergent days = systematic mismatch
    assert rep.n_divergent == len(exdiv_rows)
    assert rep.max_abs_diff > 0.015
    assert len(rep.divergent_dates) == len(exdiv_rows)


def test_single_divergent_day_is_warn_not_fail() -> None:
    a = _random_bars()
    b = a.copy()
    b.loc[b.index[42], "close"] = b.loc[b.index[42], "close"] * 1.01  # one bad tick
    rep = cross_source_reconcile(a, b)
    assert rep.verdict is Severity.WARN
    assert rep.n_divergent == 2  # the tick day and the revert day


def test_reconcile_accepts_return_series() -> None:
    a = _random_bars()
    close = pd.Series(a["close"].to_numpy(), index=pd.DatetimeIndex(a["ts"]))
    ra = close.pct_change().dropna()
    rep = cross_source_reconcile(ra, ra.copy())
    assert rep.verdict is Severity.OK
    assert rep.n_overlap == len(ra)


def test_no_overlap_fails() -> None:
    a = _random_bars(start="2010-01-01")
    b = _random_bars(start="2022-01-01")
    rep = cross_source_reconcile(a, b)
    assert rep.verdict is Severity.FAIL
    assert "overlap" in rep.message
    assert rep.n_overlap == 0


# ------------------------------------------------------------ detect_scale_break


def _level_series(n: int = 300, base: float = 4.2, seed: int = 3) -> pd.Series:
    idx = pd.bdate_range("2021-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.Series(base + rng.normal(0, 0.02, n).cumsum().clip(-1, 1), index=idx)


def test_persistent_x10_level_shift_is_a_scale_break() -> None:
    # the ^TNX class of bug: vendor silently starts reporting yield*10
    s = _level_series()
    s.iloc[150:] = s.iloc[150:] * 10.0
    rep = detect_scale_break(s)
    assert rep.severity is Severity.FAIL
    assert len(rep.detail["breaks"]) == 1
    brk = rep.detail["breaks"][0]
    assert brk["date"].startswith("2021")
    assert 8.0 < brk["ratio"] < 12.0


def test_single_day_spike_and_revert_is_not_a_scale_break() -> None:
    s = _level_series()
    s.iloc[150] = s.iloc[150] * 10.0  # bad tick, reverts next bar
    rep = detect_scale_break(s)
    assert rep.severity is not Severity.FAIL
    assert rep.detail["breaks"] == []
    assert rep.detail["n_spikes"] >= 1  # still surfaced as a bad-tick warning


def test_clean_series_has_no_scale_break() -> None:
    rep = detect_scale_break(_level_series())
    assert rep.severity is Severity.OK
    assert rep.detail["breaks"] == []


# ------------------------------------------------------------ check_schema_drift


def test_conforming_bars_have_no_schema_drift() -> None:
    rep = check_schema_drift(_random_bars())
    assert rep.severity is Severity.OK


def test_missing_column_is_schema_drift_fail() -> None:
    rep = check_schema_drift(_random_bars().drop(columns=["volume"]))
    assert rep.severity is Severity.FAIL
    assert "volume" in str(rep.detail["missing"])


def test_dtype_change_is_schema_drift_fail() -> None:
    df = _random_bars()
    df["close"] = df["close"].astype(str)  # vendor starts shipping strings
    rep = check_schema_drift(df)
    assert rep.severity is Severity.FAIL
    assert any(m["column"] == "close" for m in rep.detail["dtype_mismatches"])


def test_unexpected_extra_column_is_schema_drift_warn() -> None:
    df = _random_bars()
    df["adj_close"] = df["close"]
    rep = check_schema_drift(df)
    assert rep.severity is Severity.WARN
    assert rep.detail["extra"] == ["adj_close"]


# ---------------------------------------------------------------- pit_violations


def _fundamental_records() -> pd.DataFrame:
    # one ticker, two quarterly EPS prints: Q4-2023 filed 2024-02-01, Q1-2024 filed 2024-05-01
    return pd.DataFrame(
        {
            "ticker": ["AAPL", "AAPL"],
            "concept": ["eps", "eps"],
            "value": [1.0, 2.0],
            "period_end": pd.to_datetime(["2023-12-31", "2024-03-31"]),
            "filed_date": pd.to_datetime(["2024-02-01", "2024-05-01"]),
        }
    )


def test_value_visible_before_pubdate_is_a_violation() -> None:
    # the classic bug: panel aligned on period_end instead of filed_date, so the
    # Q4 print (public 2024-02-01) is visible from 2023-12-31
    records = _fundamental_records()
    dates = pd.bdate_range("2024-01-02", "2024-06-28")
    buggy = pd.DataFrame(index=dates, columns=["AAPL"], dtype=float)
    buggy.loc[dates < pd.Timestamp("2024-03-31"), "AAPL"] = 1.0  # visible in January!
    buggy.loc[dates >= pd.Timestamp("2024-03-31"), "AAPL"] = 2.0  # visible in April!
    viol = pit_violations(records, buggy)
    assert not viol.empty
    assert set(viol.columns) == {"ticker", "as_of", "value", "filed_date"}
    # every January date showing 1.0 is a violation; earliest one is the panel start
    assert viol["as_of"].min() == pd.Timestamp("2024-01-02")
    assert (viol["filed_date"] > viol["as_of"]).all()


def test_correctly_aligned_panel_has_no_violations() -> None:
    from quant.data.fundamentals.pit import as_of_panel

    records = _fundamental_records()
    dates = pd.DatetimeIndex(pd.bdate_range("2024-01-02", "2024-06-28"))
    clean = as_of_panel(records, dates, "eps")
    assert pit_violations(records, clean).empty


def test_long_frame_with_asof_before_pubdate_is_a_violation() -> None:
    # form (a): the panel builder emitted its own as_of assignments as a long frame
    long = pd.DataFrame(
        {
            "ticker": ["AAPL", "AAPL", "MSFT"],
            "value": [1.0, 2.0, 3.0],
            "filed_date": pd.to_datetime(["2024-02-01", "2024-05-01", "2024-02-15"]),
            "as_of": pd.to_datetime(["2024-02-01", "2024-04-30", "2024-02-15"]),
        }
    )
    viol = pit_violations(long)
    assert len(viol) == 1
    assert viol.iloc[0]["ticker"] == "AAPL"
    assert viol.iloc[0]["value"] == 2.0


# ----------------------------------------------------------------- health_report


def _seed_store(tmp_path) -> CsvBarStore:  # type: ignore[no-untyped-def]
    store = CsvBarStore(root=tmp_path)
    n = 6 * 252
    idx = pd.bdate_range("2018-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(7)
    good = _bars_from_close(idx, 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, n)))
    store.write_bars(Symbol.parse("us.stock.GOOD"), "1d", good)
    bad = _bars_from_close(idx, np.full(n, 100.0))  # constant close -> FAIL
    store.write_bars(Symbol.parse("us.stock.FLAT"), "1d", bad)
    return store


def test_csv_store_lists_symbols(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = _seed_store(tmp_path)
    assert store.symbols() == ["us.stock.FLAT", "us.stock.GOOD"]


def test_health_report_aggregates_one_fail_symbol_into_overall_fail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = _seed_store(tmp_path)
    rep = health_report(store)
    assert not rep.ok
    assert rep.worst is Severity.FAIL
    by_symbol = {r.symbol: r for r in rep.results}
    assert by_symbol["us.stock.FLAT"].verdict is Severity.FAIL
    assert by_symbol["us.stock.FLAT"].first_fail == "constant_series"
    assert by_symbol["us.stock.GOOD"].verdict is not Severity.FAIL
    assert rep.counts["fail"] == 1


def test_health_report_includes_scale_break_check(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = CsvBarStore(root=tmp_path)
    n = 6 * 252
    idx = pd.bdate_range("2018-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(11)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.005, n))
    close[n // 2 :] = close[n // 2 :] * 10.0  # persistent vendor rescale
    store.write_bars(Symbol.parse("us.stock.RESC"), "1d", _bars_from_close(idx, close))
    rep = health_report(store)
    checks = rep.results[0].checks
    assert any(c.name == "scale_break" and c.severity is Severity.FAIL for c in checks)


def test_health_report_symbol_filter_and_frame(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = _seed_store(tmp_path)
    rep = health_report(store, symbols=["us.stock.GOOD"])
    assert [r.symbol for r in rep.results] == ["us.stock.GOOD"]
    assert rep.ok
    frame = rep.to_frame()
    assert list(frame["symbol"]) == ["us.stock.GOOD"]
    for col in ("symbol", "verdict", "n_bars", "first_fail"):
        assert col in frame.columns


# ------------------------------------------------------------- CLI: data-health


def test_cli_exits_1_on_fail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli

    _seed_store(tmp_path)
    result = CliRunner().invoke(cli, ["data-health", "--root", str(tmp_path)])
    assert result.exit_code == 1
    assert "us.stock.FLAT" in result.output
    assert "fail" in result.output
    assert "constant_series" in result.output


def test_cli_exits_0_when_filtered_to_clean_symbol(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli

    _seed_store(tmp_path)
    result = CliRunner().invoke(
        cli, ["data-health", "--root", str(tmp_path), "-s", "us.stock.GOOD"]
    )
    assert result.exit_code == 0
    assert "us.stock.GOOD" in result.output
    assert "us.stock.FLAT" not in result.output

    # bare-code filter resolves against the store's symbols
    bare = CliRunner().invoke(cli, ["data-health", "--root", str(tmp_path), "-s", "GOOD"])
    assert bare.exit_code == 0
    assert "us.stock.GOOD" in bare.output


# ---------------------------------------------------------- app view (pure layer)


def test_views_data_health_returns_frame(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.app.views import data_health_table

    _seed_store(tmp_path)
    frame = data_health_table(root=tmp_path)
    assert list(frame["symbol"]) == ["us.stock.FLAT", "us.stock.GOOD"]
    assert set(frame["verdict"]) == {"fail", "ok"} or set(frame["verdict"]) == {"fail", "warn"}
    assert frame.loc[frame["symbol"] == "us.stock.FLAT", "first_fail"].iloc[0] == "constant_series"
