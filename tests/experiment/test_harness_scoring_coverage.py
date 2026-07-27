"""qs-qqk — ``run_experiment`` records its realized OOS window and blocks a crisis study whose
declared target event was never scored.

The seam choice: the guard hangs off ``run_experiment`` as an optional ``target_events=``
declaration, not off the stress-table renderer. The harness is the only place that knows both
halves of the comparison — the panel it was handed and the OOS index the engine actually
produced — and it is already the chokepoint that turns a FAIL gate into a REJECT verdict and
writes the ledger row. A renderer-side check would fire after the verdict was already recorded.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import Severity
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import load_ledger


def _close(start: str, periods: int, *, seed: int = 3) -> pd.DataFrame:
    idx = pd.date_range(start, periods=periods, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    data = 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (periods, 6)), axis=0)
    return pd.DataFrame(data, index=idx, columns=[f"S{i}" for i in range(6)])


def _signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    r = bundle["close"].pct_change(20, fill_method=None)
    return r.rank(axis=1).div(6.0).fillna(0.0)


def _run(close: pd.DataFrame, tmp_path: Path, **kw: object):  # type: ignore[no-untyped-def]
    return run_experiment(
        _signal,
        {"close": close},
        family="qqk_coverage_test",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        **kw,  # type: ignore[arg-type]
    )


def _gate(result, name: str):  # type: ignore[no-untyped-def]
    return next(g for g in result.gates if g.name == name)


def test_oos_window_is_recorded_even_with_no_declaration(tmp_path: Path) -> None:
    """AC1: the realized scoring interval reaches the ledger and the detail unconditionally —
    a report can no longer substitute the panel's span for it."""
    close = _close("2004-01-04", 5600)  # ~2004 -> 2025
    res = _run(close, tmp_path)

    cov = res.detail["oos_coverage"]
    assert cov["oos_start"] > "2014-01-01", "the split grades the back half only"
    assert str(close.index[0].date()) < "2005-01-01", "...though the panel starts in 2004"
    assert cov["oos_end"] <= str(close.index[-1].date())
    assert cov["oos_n_bars"] < len(close), "scored bars are a strict subset of the panel"

    row = load_ledger(tmp_path).iloc[-1]
    assert row["oos_start"] == cov["oos_start"]
    assert row["oos_end"] == cov["oos_end"]
    assert int(row["oos_n_bars"]) == cov["oos_n_bars"]
    assert _gate(res, "scoring_coverage").severity is Severity.OK  # nothing declared -> no block


def test_declaring_an_unscored_crisis_rejects_the_experiment(tmp_path: Path) -> None:
    """A 2004-start panel targeting the 2008 GFC never grades 2008 — REJECT, not a silent n/a."""
    close = _close("2004-01-04", 5600)
    res = _run(close, tmp_path, target_events=["gfc_2008"])

    gate = _gate(res, "scoring_coverage")
    assert gate.severity is Severity.FAIL
    assert gate.detail["not_scored"] == {"gfc_2008": "train half"}
    assert res.verdict == "REJECT", "a FAIL gate must reach the verdict, not just the detail"
    assert load_ledger(tmp_path).iloc[-1]["gate_scoring_coverage"] == "fail"


def test_declaring_a_scored_crisis_does_not_block(tmp_path: Path) -> None:
    close = _close("2004-01-04", 5600)
    res = _run(close, tmp_path, target_events=["hike_2022"])

    gate = _gate(res, "scoring_coverage")
    assert gate.severity is Severity.OK
    assert gate.detail["scored"]["hike_2022"] > 0


def test_re_slicing_the_panel_is_the_prescribed_fix(tmp_path: Path) -> None:
    """Start the panel earlier so 2008 falls in the back half: same target, now graded."""
    close = _close("1998-01-05", 3000)  # ~1998 -> 2009, so 2008 is in the scored half
    res = _run(close, tmp_path, target_events=["gfc_2008"])

    gate = _gate(res, "scoring_coverage")
    assert gate.severity is Severity.OK, gate.message
    assert gate.detail["scored"]["gfc_2008"] > 0


def test_unknown_event_name_raises_at_the_call_site(tmp_path: Path) -> None:
    close = _close("2004-01-04", 2000)
    with pytest.raises(ValueError, match="1987_crash"):
        _run(close, tmp_path, target_events=["1987_crash"])
