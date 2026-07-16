"""All-weather factor-timing tool: library loading, run, λ diagnosis, target book, CLI.

Synthetic data only — factor returns are written into a tmp FactorReturnStore; no
network, no committed-store dependency."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.factors.base import FACTOR_COLS
from quant.data.factors.store import FactorReturnStore
from quant.factortiming.allweather import load_factor_library, market_of


def _months(n: int, start: str = "1996-01-31") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="ME", tz="UTC")


def _write(store: FactorReturnStore, fid: str, ser: pd.Series) -> None:
    df = pd.DataFrame({"factor_id": fid, "date": ser.index, "ret": ser.to_numpy()})
    store.write(df[FACTOR_COLS])


# ---- market inference & library loading -------------------------------------


def test_market_of_infers_from_prefix() -> None:
    assert market_of("CN_MOM12") == "cn.stock"
    assert market_of("FX_MOM") == "fx.spot"
    assert market_of("CRYPTO_MOM") == "crypto.spot"
    assert market_of("CNIDX_SIZE") == "cn.index"  # index-spread arm: its own pool
    assert market_of("HML") == "us.stock"  # Ken French ids carry no prefix
    assert market_of("BEME_HL") == "us.stock"


def test_store_lists_factors(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    idx = _months(6)
    _write(store, "HML", pd.Series(0.01, index=idx))
    _write(store, "CN_MOM12", pd.Series(0.02, index=idx))
    assert store.list_factors() == ["CN_MOM12", "HML"]


def test_load_factor_library_filters_markets_and_aligns(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    idx = _months(24)
    _write(store, "HML", pd.Series(0.01, index=idx))
    _write(store, "CN_MOM12", pd.Series(0.02, index=idx[6:]))  # shorter history
    _write(store, "FX_MOM", pd.Series(0.03, index=idx))

    lib = load_factor_library(store, markets=("us.stock", "cn.stock"))
    assert list(lib.columns) == ["CN_MOM12", "HML"]  # FX excluded
    # complete-panel alignment: rows before CN history starts are dropped
    assert len(lib) == 18
    assert lib.notna().all().all()


def test_load_factor_library_raises_when_market_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    _write(store, "HML", pd.Series(0.01, index=_months(6)))
    with pytest.raises(ValueError, match="no factors found for markets"):
        load_factor_library(store, markets=("crypto.spot",))


# ---- λ dashboard -------------------------------------------------------------


def test_diagnose_lambda_pinned_max() -> None:
    from quant.factortiming.allweather import diagnose_lambda

    picks = pd.Series([1000.0, 1000.0, 1000.0, 1000.0, 300.0])
    assert diagnose_lambda(picks, grid_max=1000.0) == "pinned_max"


def test_diagnose_lambda_unstable_on_flip_flops() -> None:
    from quant.factortiming.allweather import diagnose_lambda

    picks = pd.Series([300.0, 0.0, 1000.0, 0.0, 1000.0])  # order-of-magnitude flips
    assert diagnose_lambda(picks, grid_max=1000.0) == "unstable"


def test_diagnose_lambda_stable() -> None:
    from quant.factortiming.allweather import diagnose_lambda

    picks = pd.Series([100.0, 300.0, 300.0, 100.0, 300.0])  # same order of magnitude
    assert diagnose_lambda(picks, grid_max=1000.0) == "stable"


# ---- full run ----------------------------------------------------------------


def _engineered_store(tmp_path, n: int = 360):  # type: ignore[no-untyped-def]
    """Two US factors + one CN factor; F0 genuinely timeable by its own momentum."""
    rng = np.random.default_rng(11)
    idx = _months(n)
    z = rng.standard_normal(n)
    f0 = np.empty(n)
    f0[0] = 0.0
    for t in range(1, n):
        f0[t] = 0.006 + 0.04 * z[t - 1] + 0.02 * rng.standard_normal()
    store = FactorReturnStore(root=tmp_path)
    _write(store, "ALPHA0", pd.Series(f0, index=idx))
    _write(store, "ALPHA1", pd.Series(0.004 + 0.03 * rng.standard_normal(n), index=idx))
    _write(store, "CN_STYLE", pd.Series(0.003 + 0.03 * rng.standard_normal(n), index=idx))
    # persist the driving predictor so the test can check causality end-to-end? —
    # not needed: allweather builds predictors from the factor panel itself.
    return store


def test_run_allweather_end_to_end(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.factortiming.allweather import AllWeatherConfig, load_factor_library, run_allweather

    store = _engineered_store(tmp_path)
    lib = load_factor_library(store, markets=("us.stock", "cn.stock"))
    res = run_allweather(lib, AllWeatherConfig(min_train=120, oos_months=12, zscore_min=24))

    s = res.summary()
    # evidence block present and finite
    for key in ("sharpe_timed_gross", "sharpe_timed_net", "sharpe_static", "ann_turnover_x"):
        assert np.isfinite(s[key])
    # costs can only hurt
    assert s["sharpe_timed_net"] <= s["sharpe_timed_gross"]
    # λ dashboard present
    assert s["lambda_diagnosis"] in {"stable", "unstable", "pinned_max"}
    # deployable target book: per-factor weights, gross exactly 1
    tw = res.target_weights
    assert set(tw.index) == {"ALPHA0", "ALPHA1", "CN_STYLE"}
    assert np.isclose(tw.abs().sum(), 1.0)
    # per-market attribution sums to the book gross
    assert np.isclose(sum(res.target_gross_by_market.values()), 1.0)


def test_run_allweather_target_uses_all_history(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # the target book must be computable even though the last OOS block ended earlier
    from quant.factortiming.allweather import AllWeatherConfig, load_factor_library, run_allweather

    store = _engineered_store(tmp_path, n=200)
    lib = load_factor_library(store, markets=("us.stock", "cn.stock"))
    res = run_allweather(lib, AllWeatherConfig(min_train=120, oos_months=12, zscore_min=24))
    assert res.target_asof == lib.index[-1]  # stamped at the latest library date


# ---- CLI ---------------------------------------------------------------------


def test_cli_allweather_prints_summary_and_book(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli

    _engineered_store(tmp_path)
    r = CliRunner().invoke(
        cli,
        ["allweather", "--store", str(tmp_path), "--markets", "us,cn", "--min-train", "120"],
    )
    assert r.exit_code == 0, r.output
    assert "lambda_diagnosis" in r.output or "λ" in r.output
    assert "ALPHA0" in r.output  # target book lists factors


def test_cli_allweather_json(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json as _json

    from click.testing import CliRunner

    from quant.cli import cli

    _engineered_store(tmp_path)
    r = CliRunner().invoke(
        cli,
        [
            "allweather",
            "--store",
            str(tmp_path),
            "--markets",
            "us,cn",
            "--min-train",
            "120",
            "--json",
        ],
    )
    assert r.exit_code == 0, r.output
    payload = _json.loads(r.output)
    assert "sharpe_timed_gross" in payload["summary"]
    assert set(payload["target_weights"]) == {"ALPHA0", "ALPHA1", "CN_STYLE"}


def test_load_factor_library_exclude_before_row_filter(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    idx = _months(24)
    _write(store, "CN_A", pd.Series(0.01, index=idx))
    _write(store, "CN_SHORT", pd.Series(0.02, index=idx[18:]))  # would truncate the pool
    lib = load_factor_library(store, markets=("cn.stock",), exclude=("CN_SHORT",))
    assert list(lib.columns) == ["CN_A"]
    assert len(lib) == 24  # full history preserved — exclusion happened before dropna
