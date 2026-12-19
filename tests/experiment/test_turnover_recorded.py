"""Every verdict must carry annualized turnover (qs-igbe).

Incident-driven: a book that **declared** a monthly rebalance (`holding=21`), because the
inverse-vol weights in its signal were **recomputed every day**, actually ran at **23.9x annual
turnover** and paid **0.19 of Sharpe** at 3bps (gross 0.296 -> net 0.105). `holding=` only tells
the engine how often rebalancing is **allowed**; it does not pin the weights for the caller --
and before this, turnover was **never recorded anywhere** in the ledger, report or tearsheet
(only trade counts and win rate), so the mismatch could not be checked.

**A net Sharpe that does not report turnover is unreadable**: the reader cannot tell "weak
signal" from "the construction traded the edge away".
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.harness import run_experiment


def _panel(n: int = 900, cols: int = 6, seed: int = 3) -> pd.DataFrame:
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _buy_and_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def _churn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Alternates the whole book between two halves every bar — maximal turnover."""
    c = bundle["close"]
    half = c.shape[1] // 2
    flip = pd.Series((np.arange(len(c)) % 2 == 0).astype(float), index=c.index)
    w = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    for i, col in enumerate(c.columns):
        w[col] = (flip if i < half else 1.0 - flip) / half
    return w


def _run(fn, tmp_path, exp_id: str):  # type: ignore[no-untyped-def]
    return run_experiment(
        fn,
        {"close": _panel()},
        family=f"turnover_probe_{exp_id}",
        lookback=20,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id=exp_id,
        use_ledger_trials=False,
    )


def test_turnover_lands_in_the_ledger_row(tmp_path) -> None:  # type: ignore[no-untyped-def]
    _run(_buy_and_hold, tmp_path, "hold")
    row = pd.read_parquet(tmp_path / "hold.parquet").iloc[0]
    assert "turnover_ann" in row.index, "every verdict must carry its annualized turnover"
    assert np.isfinite(row["turnover_ann"])


def test_a_churning_book_reads_far_higher_than_a_held_one(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The number has to be discriminating — this is the check that would have caught 23.9x."""
    _run(_buy_and_hold, tmp_path, "hold")
    _run(_churn, tmp_path, "churn")
    held = float(pd.read_parquet(tmp_path / "hold.parquet").iloc[0]["turnover_ann"])
    churned = float(pd.read_parquet(tmp_path / "churn.parquet").iloc[0]["turnover_ann"])
    assert churned > 10 * max(held, 1e-9), f"held={held:.3f} churn={churned:.3f}"
    # A book flipping its entire gross every bar turns over ~2x gross per bar, ~504x a year.
    assert churned > 100.0


def test_turnover_is_reported_in_units_of_gross_per_year(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Units matter: 'sum of |Δweight| per bar, annualized', so a buy-and-hold book is ~0."""
    res = _run(_buy_and_hold, tmp_path, "units")
    assert res.verdict in {"PASS", "REJECT"}
    held = float(pd.read_parquet(tmp_path / "units.parquet").iloc[0]["turnover_ann"])
    assert held == pytest.approx(0.0, abs=1.0), (
        "a book that never changes its weights must report ~0 turnover, not its gross"
    )
