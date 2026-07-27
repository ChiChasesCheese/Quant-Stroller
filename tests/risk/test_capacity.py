"""Spec for capacity / turnover / decay metrics in the promotion funnel (Citadel-PRD F4).

DSR/PBO answer "is the edge statistically real"; Citadel gates equally on *deployable
capacity, turnover-adjusted efficiency, and edge decay* ("$0.8 @ $5B beats $1.5 @ $100M";
efficiency scales hyperbolically as turnover falls; the alpha-zoo finding that a decay test is
the mandatory last gate). A high-Sharpe but tiny-capacity, fast-decaying signal must NOT
outrank a durable, scalable one. These are the metrics that make that judgeable.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.capacity import (
    annual_turnover,
    capacity_usd,
    decay_gate,
    deployability_metrics,
    sharpe_decay,
)


def _dates(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")


def test_turnover_is_the_alpha_combo_implementation_not_a_second_one() -> None:
    # qs-1vg6: this module and quant.alpha.combo each carried a DataFrame->float one-way
    # turnover, differing only in NaN handling — so the same book scored differently depending
    # on which import you reached for. experiment sits above alpha in the module-graph tiers,
    # so alpha.combo owns the definition and this is a re-export, not a copy.
    from quant.alpha.combo import annual_turnover as combo_annual_turnover

    assert annual_turnover is combo_annual_turnover


def test_constant_book_has_zero_turnover() -> None:
    dates = _dates(50)
    w = pd.DataFrame(0.5, index=dates, columns=["A", "B"])
    assert annual_turnover(w) == pytest.approx(0.0, abs=1e-12)


def test_full_flip_turnover() -> None:
    # book alternates all-in-A / all-in-B each period: Σ|Δw| = 2 -> one-way = 1.0 per period.
    dates = _dates(101)
    rows = [[1.0, 0.0] if i % 2 == 0 else [0.0, 1.0] for i in range(len(dates))]
    w = pd.DataFrame(rows, index=dates, columns=["A", "B"])
    # ~1.0 one-way per period, annualized by ppy.
    assert annual_turnover(w, periods_per_year=252) == pytest.approx(252.0, rel=1e-6)


def test_capacity_scales_with_adv_and_participation() -> None:
    dates = _dates(11)
    rows = [[1.0, 0.0] if i % 2 == 0 else [0.0, 1.0] for i in range(len(dates))]
    w = pd.DataFrame(rows, index=dates, columns=["A", "B"])
    adv = pd.DataFrame(1e6, index=dates, columns=["A", "B"])  # $1M ADV per name
    # each traded name has |Δw| = 1 -> capacity = participation * ADV / 1.
    assert capacity_usd(w, adv, participation=0.10) == pytest.approx(1e5, rel=1e-9)
    assert capacity_usd(w, adv, participation=0.20) == pytest.approx(2e5, rel=1e-9)


def test_capacity_is_bound_by_thinnest_name() -> None:
    dates = _dates(6)
    w = pd.DataFrame(
        [[0.0, 0.0], [1.0, 1.0], [0.0, 0.0], [1.0, 1.0], [0.0, 0.0], [1.0, 1.0]],
        index=dates,
        columns=["A", "B"],
    )
    adv = pd.DataFrame({"A": [1e7] * 6, "B": [1e5] * 6}, index=dates)  # B is thin
    # |Δw| = 1 on both; capacity set by the thin name B: 0.1 * 1e5 = 1e4.
    assert capacity_usd(w, adv, participation=0.10) == pytest.approx(1e4, rel=1e-9)


def test_sharpe_decay_flags_front_loaded_edge() -> None:
    rng = np.random.default_rng(0)
    n = 1000
    dates = _dates(n)
    first = rng.standard_normal(n // 2) * 0.01 + 0.002  # strong drift
    second = rng.standard_normal(n - n // 2) * 0.01  # drift gone
    r = pd.Series(np.concatenate([first, second]), index=dates)
    d = sharpe_decay(r)
    assert d["first_half_sharpe"] > 0
    assert d["second_half_sharpe"] < 0.5 * d["first_half_sharpe"]
    assert d["is_decaying"] is True


def test_sharpe_decay_stable_series_not_flagged() -> None:
    rng = np.random.default_rng(1)
    n = 1000
    # a clearly-positive, stationary edge (high drift/vol) -> both halves solidly Sharpe-y.
    r = pd.Series(rng.standard_normal(n) * 0.01 + 0.003, index=_dates(n))
    d = sharpe_decay(r)
    assert d["is_decaying"] is False


def test_decay_gate_warns_on_decay_ok_on_stable() -> None:
    rng = np.random.default_rng(2)
    n = 1000
    decaying = pd.Series(
        np.concatenate(
            [rng.standard_normal(n // 2) * 0.01 + 0.002, rng.standard_normal(n - n // 2) * 0.01]
        ),
        index=_dates(n),
    )
    stable = pd.Series(rng.standard_normal(n) * 0.01 + 0.003, index=_dates(n))
    assert decay_gate(decaying).severity is Severity.WARN
    assert decay_gate(stable).severity is Severity.OK
    # blocking=True escalates a decayed edge to FAIL.
    assert decay_gate(decaying, blocking=True).severity is Severity.FAIL


def test_deployability_metrics_bundles_turnover_decay_capacity() -> None:
    dates = _dates(400)
    names = ["A", "B", "C", "D"]
    rng = np.random.default_rng(7)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (400, 4)), axis=0), index=dates, columns=names
    )
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (400, 4)), index=dates, columns=names)
    # a book that rotates so turnover > 0.
    rows = [[0.5, -0.5, 0.0, 0.0] if i % 2 else [0.0, 0.0, 0.5, -0.5] for i in range(400)]
    weights = pd.DataFrame(rows, index=dates, columns=names)

    m = deployability_metrics(weights, {"close": close, "volume": volume})
    assert m["annual_turnover"] > 0
    assert "is_decaying" in m["decay"]
    assert m["capacity_usd"] > 0
    # without a volume panel, capacity is simply omitted (not a crash).
    m2 = deployability_metrics(weights, {"close": close})
    assert "capacity_usd" not in m2
    assert "annual_turnover" in m2


def test_fast_decayer_distinguished_from_durable_at_equal_overall_sharpe() -> None:
    # Two series with EQUAL full-sample mean (so naive Sharpe ranking ties them); only the
    # front-loaded one is flagged decaying. Share the SAME noise so the means match exactly.
    n = 2000
    dates = _dates(n)
    eps = np.random.default_rng(3).standard_normal(n) * 0.005
    durable = pd.Series(0.0016 + eps, index=dates)  # constant drift
    front = np.concatenate([np.full(n // 2, 0.0032), np.full(n - n // 2, 0.0)])  # mean 0.0016
    fast = pd.Series(front + eps, index=dates)
    assert durable.mean() == pytest.approx(fast.mean(), rel=1e-9)  # naive ranking ties them...
    # ... but the decay metric separates them.
    assert sharpe_decay(fast)["is_decaying"] is True
    assert sharpe_decay(durable)["is_decaying"] is False
