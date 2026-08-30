"""``run_experiment`` records ``source_script`` automatically (qs-6yyk.25).

The clutter audit (R5/R6) found that the ledger has no column tying a row back to the script
that produced it — attribution relies entirely on ``exp_id``/``family`` string literals still
being grep-able in ``research/**/*.py``, and only survived for 33 scripts by that thread. This
pins the fix: :func:`quant.experiment.harness.run_experiment` resolves its caller's
``__main__``/``sys.argv[0]`` relative to the repo root and threads it into the ledger row, with
no change required at any of the 200+ existing call sites (the parameter is new and optional).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import _resolve_source_script, run_experiment


def _panel(n: int = 60, cols: int = 4, seed: int = 7) -> pd.DataFrame:
    idx = pd.date_range("2019-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0002, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _equal_weight(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def test_run_experiment_records_whatever_the_resolver_currently_says(tmp_path: Path) -> None:
    """Pinned behavior (qs-6yyk.25): the ledger row's ``source_script`` is exactly
    ``_resolve_source_script()``'s live output for THIS process, not a hardcoded value.

    Under pytest, ``__main__``/``sys.argv[0]`` point at pytest's own entry point, never at this
    test file — Python does not expose the running test module as ``__main__``. Whether that
    resolves to a repo-relative path (``.venv/bin/pytest`` under ``uv run pytest``, since the
    checkout's own venv sits inside the repo) or ``None`` (a pytest binary living outside the
    repo) is itself environment-dependent — see the resolver's docstring. Either way it is never
    a real research script, which is the meaningful claim this test pins: THE SAME VALUE the
    resolver reports is what lands in the ledger row, with no separate/stale code path.
    """
    expected = _resolve_source_script()
    run_experiment(
        _equal_weight,
        {"close": _panel()},
        family="qs_6yyk_25_guard",
        lookback=5,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        exp_id="guard_run",
        use_ledger_trials=False,
    )
    row = pd.read_parquet(tmp_path / "guard_run.parquet").iloc[0]
    assert "source_script" in row.index
    assert row["source_script"] == expected


def test_finish_experiment_direct_callers_default_to_none(tmp_path: Path) -> None:
    """Batch callers (``alpha_queue.run_queue``) invoke ``finish_experiment`` directly, bypassing
    ``run_experiment`` — they must not silently inherit a stale/incorrect script path."""
    from quant.experiment.harness import finish_experiment, precompute_experiment

    pre = precompute_experiment(
        _equal_weight,
        {"close": _panel(seed=9)},
        family="qs_6yyk_25_guard_direct",
        lookback=5,
        holding=1,
        n_trials=1,
        exp_id="guard_run_direct",
    )
    finish_experiment(pre, ledger_root=tmp_path, use_ledger_trials=False)
    row = pd.read_parquet(tmp_path / "guard_run_direct.parquet").iloc[0]
    assert row["source_script"] is None


def test_resolve_source_script_of_a_real_script_below(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Positive control: a genuine ``__main__``-style path inside the repo DOES resolve —
    proving ``_resolve_source_script`` measures the caller, not just always returning ``None``."""
    import __main__

    fake = Path("research") / "probes" / "not_a_real_script.py"
    monkeypatch.setattr(__main__, "__file__", str(fake), raising=False)
    assert _resolve_source_script() == str(fake)


def test_resolve_source_script_outside_the_repo_is_none(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A path that cannot be made repo-relative (installed console script, /tmp wrapper, ...)
    must degrade to None rather than raise or fabricate a path."""
    import __main__

    monkeypatch.setattr(__main__, "__file__", "/definitely/not/in/the/repo.py", raising=False)
    assert _resolve_source_script() is None
