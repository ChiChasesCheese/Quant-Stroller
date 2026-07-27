"""tearsheet (qs-kuuy) — the standardized benchmark-relative report, tests-as-spec.

The disaster this pins: an absolute Sharpe that is mostly market beta read as alpha. The report
makes the benchmark mandatory (no alpha/beta separation → no report) and flags beta-domination.
"""

from __future__ import annotations

import dataclasses
import inspect

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import Severity
from quant.experiment.tearsheet import (
    Tearsheet,
    financing_gate,
    report_gate,
    strategy_tearsheet,
)


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def test_benchmark_is_a_required_argument() -> None:
    # the whole point: you cannot produce a report without the alpha/beta separation.
    params = inspect.signature(strategy_tearsheet).parameters
    assert params["benchmark"].default is inspect.Parameter.empty
    assert params["benchmark"].kind is inspect.Parameter.KEYWORD_ONLY


def test_pure_beta_strategy_is_flagged_beta_dominated() -> None:
    # a book that is just 1.5x the benchmark (leverage, zero alpha): high absolute Sharpe, but
    # its excess over the benchmark carries none of it → beta_dominated, and report_gate WARNs.
    rng = np.random.default_rng(0)
    bench = _series(rng.normal(0.0004, 0.01, 1500))
    book = _series(1.5 * bench.to_numpy())  # pure beta, no idiosyncratic alpha
    ts = strategy_tearsheet(book, benchmark=bench, family="lev", benchmark_name="mkt")
    assert ts.beta == pytest.approx(1.5, abs=0.05)
    assert ts.sharpe > 0.3  # looks like a real book on absolute Sharpe...
    assert ts.beta_dominated  # ...but it is all beta
    g = report_gate(ts)
    assert g.name == "report_beta_dominated" and g.severity is Severity.WARN


def test_real_alpha_survives_the_benchmark() -> None:
    # benchmark beta PLUS an independent positive-drift alpha stream → excess Sharpe is real.
    rng = np.random.default_rng(1)
    bench = _series(rng.normal(0.0003, 0.01, 2000))
    alpha = _series(rng.normal(0.0004, 0.004, 2000))  # idiosyncratic edge, low vol
    book = _series(bench.to_numpy() + alpha.to_numpy())
    ts = strategy_tearsheet(book, benchmark=bench, family="alpha", benchmark_name="mkt")
    assert ts.alpha_sharpe > 0.5  # residual (beta-removed) alpha is real
    assert not ts.beta_dominated
    assert report_gate(ts).severity is Severity.OK


def test_report_carries_the_full_standard_set_including_tail_and_honesty() -> None:
    rng = np.random.default_rng(2)
    bench = _series(rng.normal(0.0003, 0.01, 800))
    book = _series(rng.normal(0.0005, 0.012, 800))
    ts = strategy_tearsheet(book, benchmark=bench, n_trials=40, periods_per_year=252)
    s = ts.summary()
    # the whole standard set is present (comparability), incl. tail + the honest campaign count
    for k in (
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown",
        "var_95",
        "cvar_95",
        "beta",
        "alpha_ann",
        "information_ratio",
        "alpha_sharpe",
        "n_trials",
    ):
        assert k in s
    assert s["n_trials"] == 40
    assert ts.cvar_95 <= ts.var_95  # expected shortfall is at least as bad as VaR
    assert isinstance(ts, Tearsheet)


def test_too_few_observations_raises_not_silently_zeros() -> None:
    with pytest.raises(ValueError, match=">=2 aligned"):
        strategy_tearsheet(_series(np.array([0.01])), benchmark=_series(np.array([0.01])))


# --------------------------------------------------------------------------------------
# qs-mrf2 — financing disclosure. The disaster this pins: the C7 FP-BAB "weak lead"
# (research/scout_gate_qs5cu_results.json) ran ``avg_net_exposure = +0.6348`` and reported
# +4.88%/yr gross with ``risk_free=0.0`` — i.e. it kept 63.5% of the book's capital net long
# and charged nothing for it, while ``compute_metrics``'s own docstring says rf=0 is correct
# ONLY for a self-financing market-neutral book. The independent control is in the same file:
# the SAME signal, dollar+beta neutralised (``cap_0.0``, net -0.0055), earned -0.06%/yr. So the
# headline was the net-long tilt, not the signal. Net exposure and the financing rate are now
# mandatory fields of every report — you cannot mint a Sharpe without stating both.
# --------------------------------------------------------------------------------------

C7_FP_BAB_NET = 0.6348  # scout_gate_qs5cu_results.json → c7_bab/variants/fp_bab
C7_CAP0_NET = -0.0055  # ... /cap_0.0 — the dollar+beta-neutral control


def test_every_report_must_state_net_exposure_and_financing_rate() -> None:
    # forced disclosure: both are REQUIRED dataclass fields (no default), so no Tearsheet can
    # exist without them on the record — the same "incomplete report is not a report" rule the
    # mandatory benchmark uses.
    names = {f.name: f for f in dataclasses.fields(Tearsheet)}
    for k in ("net_exposure", "financing_rate"):
        assert k in names, f"{k} must be a Tearsheet field"
        assert names[k].default is dataclasses.MISSING
        assert names[k].default_factory is dataclasses.MISSING  # type: ignore[misc]


def test_net_long_book_charged_zero_financing_is_flagged() -> None:
    # the C7 FP-BAB shape: 63.5% net long, Sharpe computed with risk_free=0.0.
    rng = np.random.default_rng(3)
    bench = _series(rng.normal(0.0003, 0.01, 1200))
    book = _series(rng.normal(0.0002, 0.008, 1200))
    ts = strategy_tearsheet(
        book, benchmark=bench, family="c7_fp_bab", net_exposure=C7_FP_BAB_NET, risk_free=0.0
    )
    assert ts.net_exposure == pytest.approx(C7_FP_BAB_NET)
    assert ts.financing_rate == 0.0
    assert ts.financing_undisclosed  # the flag, not a footnote
    s = ts.summary()
    assert s["net_exposure"] == pytest.approx(C7_FP_BAB_NET, abs=1e-4)
    assert s["financing_rate"] == 0.0
    assert s["financing_undisclosed"] is True
    g = financing_gate(ts)
    assert g.name == "financing_disclosure" and g.severity is Severity.WARN
    assert "0.63" in g.message  # the size is named in the message, not buried in detail
    assert g.detail["net_exposure"] == pytest.approx(C7_FP_BAB_NET)


def test_self_financing_neutral_book_passes_with_zero_risk_free() -> None:
    # the cap_0.0 control: dollar-neutral, ties up no net capital → rf=0 IS the correct rate.
    rng = np.random.default_rng(4)
    bench = _series(rng.normal(0.0003, 0.01, 1200))
    book = _series(rng.normal(0.0002, 0.008, 1200))
    ts = strategy_tearsheet(
        book, benchmark=bench, family="c7_cap0", net_exposure=C7_CAP0_NET, risk_free=0.0
    )
    assert not ts.financing_undisclosed
    assert ts.summary()["financing_undisclosed"] is False
    assert financing_gate(ts).severity is Severity.OK


def test_charging_the_financing_rate_lowers_the_sharpe_by_rate_over_vol() -> None:
    # the whole point of the disclosure: the free ride is worth something. For a per-period
    # excess of (r - rf/ppy), Sharpe drops by exactly rf / (sigma*sqrt(ppy)) = rf / ann_vol —
    # hand algebra, independent of the implementation.
    rng = np.random.default_rng(5)
    bench = _series(rng.normal(0.0003, 0.01, 1500))
    book = _series(rng.normal(0.0004, 0.009, 1500))
    common = dict(benchmark=bench, net_exposure=C7_FP_BAB_NET)
    free = strategy_tearsheet(book, risk_free=0.0, **common)  # type: ignore[arg-type]
    charged = strategy_tearsheet(book, risk_free=0.04, **common)  # type: ignore[arg-type]
    assert charged.sharpe == pytest.approx(free.sharpe - 0.04 / free.ann_vol, rel=0.02)
    # ... and a disclosed, charged financing rate is no longer a warning
    assert not charged.financing_undisclosed
    g = financing_gate(charged)
    assert g.severity is Severity.OK
    # the drag actually booked (net exposure x rate) is on the record
    assert g.detail["financing_drag_ann"] == pytest.approx(C7_FP_BAB_NET * 0.04)
