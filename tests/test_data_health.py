"""Spec for the data-health layer, slice 1 (BACKLOG 框架高优先 #2).

``audit_bars`` already vets ONE series from ONE source. The missing half starts with
**cross-source reconciliation**: the same symbol pulled from two vendors should have
near-identical RETURN series — a divergence on specific days is the fingerprint of an
adjustment-basis mismatch (one source adjusted for a dividend, the other not), and a
constant PRICE ratio far from 1 is the fingerprint of a unit/scale drift (the ^TNX x10
class of bug). Plus a batch runner: audit every committed symbol and summarize.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.health import batch_audit, reconcile_series


def _px(seed: int = 0, n: int = 300) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-03", periods=n, freq="B", tz="UTC")
    return pd.Series(100 * np.cumprod(1 + rng.normal(0.0003, 0.01, n)), index=idx)


def test_identical_sources_reconcile_clean() -> None:
    a = _px()
    rep = reconcile_series(a, a.copy())
    assert rep.ok
    assert rep.n_mismatch_days == 0
    assert rep.price_ratio == 1.0
    assert rep.return_corr > 0.999999


def test_adjustment_mismatch_is_fingerprinted_to_the_day() -> None:
    a = _px(1)
    b = a.copy()
    # source b missed a 3% dividend adjustment: all prices BEFORE the ex-date sit 3% higher,
    # so exactly one daily return differs (the ex-date) — the classic adjustment fingerprint.
    ex_date = b.index[150]
    b.loc[b.index < ex_date] *= 1.03
    rep = reconcile_series(a, b)
    assert not rep.ok
    assert rep.n_mismatch_days == 1
    assert rep.worst_days[0] == ex_date


def test_scale_drift_shows_in_price_ratio_not_returns() -> None:
    a = _px(2)
    b = a * 10.0  # unit change (the ^TNX x10 class): returns identical, level 10x
    rep = reconcile_series(a, b)
    assert rep.n_mismatch_days == 0  # returns agree...
    assert rep.price_ratio == 10.0  # ...but the level exposes the drift
    assert not rep.ok


def test_partial_overlap_compares_common_days_only() -> None:
    a = _px(3)
    b = a.iloc[50:-50].copy()  # shorter history from the second vendor
    rep = reconcile_series(a, b)
    assert rep.ok
    assert rep.n_common == len(b) - 1  # returns on the shared days only
    tiny = reconcile_series(a, a.iloc[:5])  # too little overlap to judge
    assert not tiny.ok
    assert tiny.n_common < 30


def test_batch_audit_summarizes_and_flags_the_corrupt_symbol(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore(root=tmp_path)
    idx = pd.date_range("2023-01-02", periods=260, freq="B", tz="UTC")
    rng = np.random.default_rng(4)

    def bars(px: np.ndarray) -> pd.DataFrame:
        return pd.DataFrame(
            {"ts": idx, "open": px, "high": px * 1.01, "low": px * 0.99, "close": px, "volume": 1e6}
        )

    clean = 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, 260))
    store.write_bars(Symbol.parse("us.stock.GOOD"), "1d", bars(clean))
    corrupt_bars = bars(clean.copy())
    # an OHLC integrity violation (low above high) — deterministic FAIL-level corruption.
    corrupt_bars.loc[100, "low"] = corrupt_bars.loc[100, "high"] * 2.0
    store.write_bars(Symbol.parse("us.stock.BAD"), "1d", corrupt_bars)

    # one year of bars: relax the years thresholds so sample size isn't the story here.
    report = batch_audit(root=tmp_path, min_years_fail=0.5, min_years_warn=0.5)
    assert set(report["symbol"]) == {"us.stock.GOOD", "us.stock.BAD"}
    by = report.set_index("symbol")
    assert by.loc["us.stock.BAD", "severity"] == "fail"
    assert by.loc["us.stock.GOOD", "severity"] in {"ok", "warn"}
    assert "worst_check" in report.columns


def test_cli_data_health_reports_and_exits_nonzero_on_fail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli
    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore(root=tmp_path)
    idx = pd.date_range("2018-01-02", periods=1600, freq="B", tz="UTC")  # >6y: no size flag
    rng = np.random.default_rng(5)
    px = 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, 1600))
    good = pd.DataFrame(
        {"ts": idx, "open": px, "high": px * 1.01, "low": px * 0.99, "close": px, "volume": 1e6}
    )
    store.write_bars(Symbol.parse("us.stock.OKAY"), "1d", good)
    bad = good.copy()
    bad.loc[500, "low"] = bad.loc[500, "high"] * 2.0
    store.write_bars(Symbol.parse("us.stock.EVIL"), "1d", bad)

    result = CliRunner().invoke(cli, ["data-health", "--root", str(tmp_path)])
    assert result.exit_code == 1  # a FAIL symbol reddens the pipeline
    assert "us.stock.EVIL" in result.output and "ohlc" in result.output
    assert "fail=1" in result.output


def test_scale_drift_detects_a_sustained_x10_replatform() -> None:
    from quant.data.health import scale_drift

    rng = np.random.default_rng(6)
    n = 400
    idx = pd.date_range("2022-01-03", periods=n, freq="B", tz="UTC")
    px = 100 * np.cumprod(1 + rng.normal(0.0, 0.005, n))
    px[200:] *= 10.0  # vendor changed units mid-history: level re-platforms x10 and STAYS
    drift = scale_drift(pd.Series(px, index=idx))
    assert drift is not None
    assert drift.date == idx[200]
    assert drift.factor == pytest.approx(10.0, rel=0.05)


def test_scale_drift_ignores_a_spike_reversal_and_clean_series() -> None:
    from quant.data.health import scale_drift

    rng = np.random.default_rng(7)
    n = 400
    idx = pd.date_range("2022-01-03", periods=n, freq="B", tz="UTC")
    clean = 100 * np.cumprod(1 + rng.normal(0.0, 0.005, n))
    assert scale_drift(pd.Series(clean, index=idx)) is None
    spike = clean.copy()
    spike[200] *= 10.0  # one bad print that REVERTS next day: outlier, not a unit change
    assert scale_drift(pd.Series(spike, index=idx)) is None
