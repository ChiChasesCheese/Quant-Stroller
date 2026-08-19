"""Spec for Alpha League — vault signal sharing + low-corr combination entry (G2.5 / qs-1yp.7).

Internal signal catalog from vault *meta* (no payload load for browse), return-stream
correlation matrix, and one-click feed into ``ensemble_signals`` / ``gate_book``.
Hermetic: tmp_path vault only; zero network.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant import vault


def _factor_long(dates: pd.DatetimeIndex, names: list[str], values: np.ndarray) -> pd.DataFrame:
    rows = [
        {"datetime": d, "instrument": n, "value": float(values[i, j])}
        for i, d in enumerate(dates)
        for j, n in enumerate(names)
    ]
    return pd.DataFrame(rows)


def _seed_vault(root: Path) -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="B", tz="UTC")
    names = ["A", "B", "C", "D"]
    rng = np.random.default_rng(0)
    # Two nearly-identical factors (high corr) + one orthogonal.
    base = rng.standard_normal((len(dates), len(names)))
    ortho = rng.standard_normal((len(dates), len(names)))
    for fid, panel, fam in (
        ("sig_mom", base, "momentum"),
        ("sig_mom_twin", base + 0.01 * rng.standard_normal(base.shape), "momentum"),
        ("sig_carry", ortho, "carry"),
    ):
        vault.save_factor(
            _factor_long(dates, names, panel),
            vault.FactorMeta(
                factor_id=fid,
                name=fid,
                family=fam,
                source="jungle",
                universe="test",
                recipe=f"test::{fid}",
                metrics={"rank_ic": 0.02},
                extra={"n_candidates": 5},
            ),
            root=root,
        )

    idx = dates
    # Strategy equities: twin pair + independent sleeve.
    eq_a = (1.0 + pd.Series(rng.normal(0.0005, 0.01, len(idx)), index=idx)).cumprod()
    eq_twin = (1.0 + pd.Series(eq_a.pct_change().fillna(0.0) + 1e-6, index=idx)).cumprod()
    eq_b = (1.0 + pd.Series(rng.normal(0.0004, 0.012, len(idx)), index=idx)).cumprod()
    for sid, eq, fids in (
        ("pod_a", eq_a, ["sig_mom"]),
        ("pod_a_twin", eq_twin, ["sig_mom_twin"]),
        ("pod_b", eq_b, ["sig_carry"]),
    ):
        vault.save_strategy(
            eq,
            vault.StrategyMeta(
                strategy_id=sid,
                name=sid,
                factor_ids=fids,
                market="us.stock",
                metrics={"sharpe": 0.6},
                extra={"verdict": "PASS"},
            ),
            root=root,
        )


def test_signal_catalog_lists_vault_meta_without_payloads(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import signal_catalog

    _seed_vault(tmp_path)
    cat = signal_catalog(root=tmp_path)
    assert set(cat["kind"]) >= {"factor", "strategy"}
    assert {"signal_id", "kind", "family", "name", "source"} <= set(cat.columns)
    assert set(cat.loc[cat["kind"] == "factor", "signal_id"]) == {
        "sig_mom",
        "sig_mom_twin",
        "sig_carry",
    }
    assert set(cat.loc[cat["kind"] == "strategy", "signal_id"]) == {
        "pod_a",
        "pod_a_twin",
        "pod_b",
    }
    # Meta-only browse: catalog must not require loading parquet payloads to build.
    assert cat.loc[cat["signal_id"] == "sig_mom", "family"].iloc[0] == "momentum"


def test_signal_catalog_empty_vault(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import signal_catalog

    cat = signal_catalog(root=tmp_path / "missing")
    assert cat.empty
    assert list(cat.columns) == [
        "signal_id",
        "kind",
        "family",
        "name",
        "source",
        "universe",
        "recipe",
        "metrics",
        "extra",
    ]


def test_strategy_corr_matrix_from_vault(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import strategy_corr_matrix

    _seed_vault(tmp_path)
    corr = strategy_corr_matrix(root=tmp_path)
    assert list(corr.index) == ["pod_a", "pod_a_twin", "pod_b"]
    assert float(corr.loc["pod_a", "pod_a"]) == pytest.approx(1.0)
    assert float(corr.loc["pod_a", "pod_a_twin"]) > 0.95
    assert abs(float(corr.loc["pod_a", "pod_b"])) < 0.35


def test_select_low_corr_drops_redundant(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import select_low_corr, strategy_corr_matrix

    _seed_vault(tmp_path)
    corr = strategy_corr_matrix(root=tmp_path)
    kept = select_low_corr(corr, max_corr=0.4)
    assert "pod_a" in kept or "pod_a_twin" in kept
    assert not ({"pod_a", "pod_a_twin"} <= set(kept))
    assert "pod_b" in kept


def test_feed_gate_book_one_click(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import feed_gate_book
    from quant.portfolio.allocation import PodRiskLimits

    _seed_vault(tmp_path)
    limits = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)
    res = feed_gate_book(
        root=tmp_path,
        max_corr=0.4,
        n_trials=1,
        window=126,
        limits=limits,
        ledger_root=tmp_path / "ledger",
        family="alpha_league_test",
    )
    assert res.verdict in {"PASS", "REJECT"}
    assert set(res.allocation.weights.columns) <= {"pod_a", "pod_a_twin", "pod_b"}
    assert "pod_b" in res.allocation.weights.columns
    # Twin pair must not both survive the low-corr filter into the book.
    cols = set(res.allocation.weights.columns)
    assert not ({"pod_a", "pod_a_twin"} <= cols)


def test_feed_ensemble_one_click(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import feed_ensemble

    _seed_vault(tmp_path)
    dates = pd.date_range("2020-01-01", periods=320, freq="B", tz="UTC")
    names = ["A", "B", "C", "D"]
    rng = np.random.default_rng(1)
    returns = pd.DataFrame(
        rng.standard_normal((len(dates), len(names))) * 0.01, index=dates, columns=names
    )
    book = feed_ensemble(
        returns,
        root=tmp_path,
        max_corr=0.5,
        method="equal",
        window=None,
        frac=0.5,
    )
    assert book.shape == returns.shape
    assert list(book.columns) == names
    # Gross exposure finite; not an all-zero book.
    assert float(book.abs().sum(axis=1).mean()) > 0.0


def test_feed_ensemble_explicit_ids_skip_corr_filter(tmp_path: Path) -> None:
    from quant.experiment.alpha_league import feed_ensemble

    _seed_vault(tmp_path)
    dates = pd.date_range("2020-01-01", periods=320, freq="B", tz="UTC")
    names = ["A", "B", "C", "D"]
    rng = np.random.default_rng(2)
    returns = pd.DataFrame(
        rng.standard_normal((len(dates), len(names))) * 0.01, index=dates, columns=names
    )
    book = feed_ensemble(
        returns,
        factor_ids=["sig_mom", "sig_carry"],
        root=tmp_path,
        method="equal",
        window=None,
        frac=0.5,
    )
    assert book.shape == returns.shape
    assert float(book.abs().sum(axis=1).mean()) > 0.0
