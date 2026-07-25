"""seeds_battery → screen_pool migration (qs-hq6c) — hermetic parity / honesty tests.

Pins: (1) external_search floor = scan-size ``n_trials`` even when the distilled pool is
tiny / split by horizon; (2) exp_id space stays ``sdbat_us_<seed_id>``; (3) formulas are
``fixed_direction`` so direction is not part of the search charge.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.battery import charge_batch
from tests.conftest import REPO_ROOT


def _load_seeds_battery():
    path = REPO_ROOT / "research" / "seeds_battery.py"
    spec = importlib.util.spec_from_file_location("seeds_battery", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _panels(n_names: int = 6, n_days: int = 400) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2020-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    rng = np.random.default_rng(0)
    drift = np.linspace(0.0002, 0.0012, n_names)
    steps = rng.normal(0.0, 0.01, size=(n_days, n_names)) + drift
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=idx, columns=cols)
    return {
        "close": close,
        "open": close,
        "high": close * 1.001,
        "low": close * 0.999,
        "volume": pd.DataFrame(1e6, index=idx, columns=cols),
    }


def _seed(sid: str, *, horizon: int, lookback: int = 10) -> dict:
    return {
        "id": sid,
        "name": sid,
        "horizon_days": horizon,
        "formula_py": f"(close / close.shift({lookback}) - 1)",
    }


def test_seed_recipe_is_fixed_direction() -> None:
    sb = _load_seeds_battery()
    rec = sb.seed_recipe(_seed("mom10", horizon=21))
    assert rec.fixed_direction is True
    assert rec.id == "mom10"
    assert rec.source == "seeds_battery(scout)"


def test_external_search_floor_equals_scan_size(tmp_path: Path) -> None:
    """Distilled pool of 2 from a 30-paper scan must charge n_trials=30, not 2."""
    sb = _load_seeds_battery()
    scan = 30
    seeds = [_seed("a", horizon=21), _seed("b", horizon=5)]
    # same floor screen_pool uses: max(derived, external_search)
    assert charge_batch(len(seeds), external_search=scan) == scan

    reports = sb.run_seeds_battery(
        seeds,
        _panels(),
        n_trials=scan,
        ledger_root=tmp_path / "led",
        vault_root=tmp_path / "vault",
    )
    assert len(reports) == 2  # grouped by horizon_days
    assert all(r.honest_trials == scan for r in reports)
    scored = [r for rep in reports for r in rep.scored]
    assert {r.exp_id for r in scored} == {"sdbat_us_a", "sdbat_us_b"}
    assert all(r.honest_trials == scan for r in scored)


def test_horizon_grouping_does_not_undercharge(tmp_path: Path) -> None:
    """A singleton horizon group still pays the full scan-size floor."""
    sb = _load_seeds_battery()
    scan = 30
    reports = sb.run_seeds_battery(
        [_seed("solo", horizon=21)],
        _panels(),
        n_trials=scan,
        ledger_root=tmp_path / "led",
        vault_root=tmp_path / "vault",
    )
    assert len(reports) == 1
    assert reports[0].honest_trials == scan
    assert reports[0].scored[0].exp_id == "sdbat_us_solo"
