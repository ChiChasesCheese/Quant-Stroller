# Agent-Driven Research Framework v1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the mandatory `run_experiment` chokepoint and its robustness gates so every backtest runs through cleaned/versioned data, automatic leakage + deflated-Sharpe gates, and an append-only ledger.

**Architecture:** New `quant.experiment` package (gates, splits, ledger, harness) plus `quant.data.artifacts` (cleaned, content-hashed data artifacts). The harness owns the whole pipeline: load artifact → purged/embargoed walk-forward → drive a strategy's signal function → costs → metrics → gates → ledger. Reuses existing `quant.data.quality.Severity`, `quant.strategy` ABCs, and `quant.backtest.metrics`.

**Tech Stack:** Python 3.11, pandas≥2, numpy<2, duckdb, pytest, ruff (lint+format), mypy strict.

## Global Constraints

- Python 3.11+; PEP 604 unions; `datetime.UTC`.
- `uv run ruff check .` and `uv run ruff format .` clean on new files; `uv run mypy src` adds zero new errors (26 pre-existing alpaca/grid/config errors are not ours).
- pandas ≥ 2.x; numpy < 2.0.
- Tests never hit the network.
- Reuse `Severity` from `quant.data.quality` (do not redefine).
- Only `ledger/*.parquet` and artifact `manifest` JSON go into git; bulk price parquet stays gitignored.
- All timestamps tz-aware UTC.

---

### Task 1: Gates foundation — `GateResult`, truncation-invariance gate, data-quality gate

**Files:**
- Create: `src/quant/experiment/__init__.py` (empty)
- Create: `src/quant/experiment/gates.py`
- Test: `tests/experiment/test_experiment_gates.py`

**Interfaces:**
- Consumes: `quant.data.quality.Severity`
- Produces:
  - `@dataclass GateResult(name: str, severity: Severity, message: str, detail: dict[str, Any])`
  - `truncation_invariance_gate(signal_fn: Callable[[pd.DataFrame], pd.DataFrame], close: pd.DataFrame, *, truncate: int = 20, tol: float = 1e-9) -> GateResult`
  - `data_quality_gate(close: pd.DataFrame, *, max_abs_return: float = 0.5) -> GateResult`

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_gates.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import (
    GateResult,
    data_quality_gate,
    truncation_invariance_gate,
)


def _panel(n: int = 120, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    data = 100 * np.cumprod(1 + rng.normal(0, 0.01, (n, cols)), axis=0)
    return pd.DataFrame(data, index=idx, columns=[f"S{i}" for i in range(cols)])


def causal_signal(close: pd.DataFrame) -> pd.DataFrame:
    # rank by trailing 20d return — strictly backward-looking
    return close.pct_change(20).rank(axis=1)


def leaky_signal(close: pd.DataFrame) -> pd.DataFrame:
    # peeks one bar ahead — must be caught
    return close.shift(-1).rank(axis=1)


def test_truncation_gate_passes_causal_signal() -> None:
    res = truncation_invariance_gate(causal_signal, _panel())
    assert isinstance(res, GateResult)
    assert res.severity is Severity.OK


def test_truncation_gate_fails_leaky_signal() -> None:
    res = truncation_invariance_gate(leaky_signal, _panel())
    assert res.severity is Severity.FAIL


def test_data_quality_gate_flags_uncleaned_spike() -> None:
    p = _panel()
    p.iloc[50, 0] = p.iloc[49, 0] * 5.0  # 400% jump survived cleaning
    res = data_quality_gate(p)
    assert res.severity is Severity.FAIL
    assert res.detail["n_bad"] >= 1


def test_data_quality_gate_ok_on_clean_panel() -> None:
    assert data_quality_gate(_panel()).severity is Severity.OK
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_gates.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.experiment'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/experiment/__init__.py
```

```python
# src/quant/experiment/gates.py
"""Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.data.quality import Severity


@dataclass
class GateResult:
    name: str
    severity: Severity
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


def truncation_invariance_gate(
    signal_fn: Callable[[pd.DataFrame], pd.DataFrame],
    close: pd.DataFrame,
    *,
    truncate: int = 20,
    tol: float = 1e-9,
) -> GateResult:
    """Recompute the signal on a future-truncated panel; if values on the shared
    earlier dates change, the signal peeks ahead → FAIL (mechanical lookahead catch)."""
    full = signal_fn(close)
    trunc = signal_fn(close.iloc[:-truncate])
    shared = trunc.index
    diff = (full.loc[shared] - trunc).abs()
    max_diff = float(np.nanmax(diff.to_numpy())) if diff.size else 0.0
    if max_diff > tol:
        return GateResult(
            "truncation_invariance",
            Severity.FAIL,
            f"signal changes by {max_diff:.2e} when future bars are removed — lookahead",
            {"max_diff": max_diff},
        )
    return GateResult("truncation_invariance", Severity.OK, "no lookahead", {"max_diff": max_diff})


def data_quality_gate(close: pd.DataFrame, *, max_abs_return: float = 0.5) -> GateResult:
    """Post-clean safety net: any remaining |daily return| > threshold is corrupt data."""
    rets = close.pct_change()
    bad = int((rets.abs() > max_abs_return).to_numpy().sum())
    if bad:
        return GateResult(
            "data_quality",
            Severity.FAIL,
            f"{bad} bars with |return|>{max_abs_return:.0%} — uncleaned corrupt ticks",
            {"n_bad": bad},
        )
    return GateResult("data_quality", Severity.OK, "no extreme returns", {"n_bad": 0})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/experiment/test_experiment_gates.py -q && uv run ruff check src/quant/experiment/gates.py tests/experiment/test_experiment_gates.py && uv run mypy src/quant/experiment/gates.py`
Expected: 4 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/experiment/__init__.py src/quant/experiment/gates.py tests/experiment/test_experiment_gates.py
git commit -m "feat(experiment): GateResult + truncation-invariance + data-quality gates"
```

---

### Task 2: Deflated Sharpe gate

**Files:**
- Create: `src/quant/experiment/stats.py`
- Modify: `src/quant/experiment/gates.py` (add `deflated_sharpe_gate`)
- Test: `tests/experiment/test_experiment_stats.py`

**Interfaces:**
- Consumes: `GateResult`, `Severity`
- Produces:
  - `probabilistic_sharpe_ratio(sr: float, n_obs: int, sr_benchmark: float = 0.0, skew: float = 0.0, kurt: float = 3.0) -> float` — annualized `sr`, internal de-annualization assumes 252.
  - `expected_max_sharpe(n_trials: int, trials_sr_std: float) -> float`
  - `deflated_sharpe_gate(returns: pd.Series, n_trials: int, *, min_prob: float = 0.95, periods_per_year: int = 252) -> GateResult`

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_stats.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import expected_max_sharpe, probabilistic_sharpe_ratio


def test_psr_increases_with_sharpe() -> None:
    low = probabilistic_sharpe_ratio(0.2, 1000)
    high = probabilistic_sharpe_ratio(2.0, 1000)
    assert 0.0 <= low <= high <= 1.0
    assert high > 0.9


def test_expected_max_sharpe_grows_with_trials() -> None:
    assert expected_max_sharpe(50, 1.0) > expected_max_sharpe(2, 1.0) > 0


def test_dsr_gate_passes_strong_few_trials() -> None:
    rng = np.random.default_rng(0)
    r = pd.Series(rng.normal(0.001, 0.01, 1500))  # daily Sharpe ~ 0.1 -> annual ~1.6
    res = deflated_sharpe_gate(r, n_trials=2)
    assert res.severity is Severity.OK


def test_dsr_gate_fails_noise_many_trials() -> None:
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.0, 0.01, 500))  # ~zero edge
    res = deflated_sharpe_gate(r, n_trials=50)
    assert res.severity is Severity.FAIL
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_stats.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.experiment.stats'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/experiment/stats.py
"""Probabilistic / Deflated Sharpe (Bailey & López de Prado)."""

from __future__ import annotations

import numpy as np
from scipy.stats import norm

_EULER = 0.5772156649


def probabilistic_sharpe_ratio(
    sr: float, n_obs: int, sr_benchmark: float = 0.0, skew: float = 0.0, kurt: float = 3.0
) -> float:
    """P(true Sharpe > benchmark). `sr`/`sr_benchmark` are annualized (252)."""
    if n_obs < 2:
        return 0.0
    srp = sr / np.sqrt(252)  # de-annualize to per-observation
    bp = sr_benchmark / np.sqrt(252)
    denom = np.sqrt(1.0 - skew * srp + (kurt - 1.0) / 4.0 * srp**2)
    z = (srp - bp) * np.sqrt(n_obs - 1) / denom
    return float(norm.cdf(z))


def expected_max_sharpe(n_trials: int, trials_sr_std: float) -> float:
    """Expected maximum annualized Sharpe under `n_trials` null trials."""
    n = max(int(n_trials), 2)
    a = (1 - _EULER) * norm.ppf(1 - 1.0 / n)
    b = _EULER * norm.ppf(1 - 1.0 / (n * np.e))
    return float(trials_sr_std * (a + b))
```

```python
# add to src/quant/experiment/gates.py
from quant.experiment.stats import expected_max_sharpe, probabilistic_sharpe_ratio


def deflated_sharpe_gate(
    returns: "pd.Series",
    n_trials: int,
    *,
    min_prob: float = 0.95,
    periods_per_year: int = 252,
) -> GateResult:
    """Block if the best-of-n_trials Sharpe doesn't beat the expected max under the null."""
    r = returns.dropna()
    if r.std() == 0 or len(r) < 30:
        return GateResult("deflated_sharpe", Severity.FAIL, "degenerate / too few returns", {})
    sr = float(r.mean() / r.std() * np.sqrt(periods_per_year))
    skew = float(r.skew())
    kurt = float(r.kurt() + 3.0)
    benchmark = expected_max_sharpe(n_trials, trials_sr_std=1.0 / np.sqrt(periods_per_year * len(r)) * np.sqrt(periods_per_year))
    prob = probabilistic_sharpe_ratio(sr, len(r), benchmark, skew, kurt)
    sev = Severity.OK if prob >= min_prob else Severity.FAIL
    return GateResult(
        "deflated_sharpe",
        sev,
        f"Sharpe {sr:.2f}, P(real|{n_trials} trials)={prob:.2f} (need {min_prob})",
        {"sharpe": sr, "prob": prob, "n_trials": n_trials, "benchmark_sr": benchmark},
    )
```

Note: `trials_sr_std` here uses the analytic null SD of an annualized Sharpe over `len(r)` obs (≈ `sqrt(252/len(r))`); this keeps the benchmark self-contained when per-trial Sharpes aren't all retained. The harness passes the true `n_trials` from the param grid.

Add `scipy` to deps if absent: check `uv run python -c "import scipy"`; if it fails, run `uv add scipy`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run python -c "import scipy" || uv add scipy; uv run pytest tests/experiment/test_experiment_stats.py -q && uv run ruff check src/quant/experiment/stats.py && uv run mypy src/quant/experiment/stats.py`
Expected: 4 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/experiment/stats.py src/quant/experiment/gates.py tests/experiment/test_experiment_stats.py pyproject.toml uv.lock
git commit -m "feat(experiment): deflated Sharpe gate (Bailey-Lopez de Prado)"
```

---

### Task 3: Purged + embargoed walk-forward splits

**Files:**
- Create: `src/quant/experiment/splits.py`
- Test: `tests/experiment/test_experiment_splits.py`

**Interfaces:**
- Produces: `purged_embargo_split(index: pd.DatetimeIndex, *, n_folds: int = 5, embargo: int) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]` — expanding-window train/test pairs; the last `embargo` train rows before each test fold are purged.

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_splits.py
from __future__ import annotations

import pandas as pd

from quant.experiment.splits import purged_embargo_split


def test_splits_are_expanding_and_disjoint() -> None:
    idx = pd.date_range("2020-01-01", periods=600, freq="B", tz="UTC")
    folds = purged_embargo_split(idx, n_folds=5, embargo=10)
    assert len(folds) == 5
    for train, test in folds:
        assert train.max() < test.min()  # train strictly before test
        assert len(train.intersection(test)) == 0


def test_embargo_gap_enforced() -> None:
    idx = pd.date_range("2020-01-01", periods=600, freq="B", tz="UTC")
    train, test = purged_embargo_split(idx, n_folds=5, embargo=10)[2]
    gap = idx.get_loc(test.min()) - idx.get_loc(train.max())
    assert gap > 10  # at least embargo rows purged between train end and test start
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_splits.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.experiment.splits'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/experiment/splits.py
"""Purged + embargoed expanding walk-forward (López de Prado), keyed on a date index."""

from __future__ import annotations

import numpy as np
import pandas as pd


def purged_embargo_split(
    index: pd.DatetimeIndex, *, n_folds: int = 5, embargo: int
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Expanding train window, each followed by an embargo gap, then a test fold.

    The test folds tile the back portion of the series; the `embargo` rows immediately
    before a test fold are purged from its training set so trailing-window features
    can't straddle the boundary."""
    n = len(index)
    test_starts = np.linspace(n // 2, n, n_folds + 1, dtype=int)
    folds: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]] = []
    for i in range(n_folds):
        lo, hi = test_starts[i], test_starts[i + 1]
        test = index[lo:hi]
        train_end = max(lo - embargo, 0)
        train = index[:train_end]
        if len(train) and len(test):
            folds.append((train, test))
    return folds
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/experiment/test_experiment_splits.py -q && uv run ruff check src/quant/experiment/splits.py && uv run mypy src/quant/experiment/splits.py`
Expected: 2 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/experiment/splits.py tests/experiment/test_experiment_splits.py
git commit -m "feat(experiment): purged + embargoed walk-forward splits"
```

---

### Task 4: Append-only ledger + crowding warn

**Files:**
- Create: `src/quant/experiment/ledger.py`
- Modify: `src/quant/experiment/gates.py` (add `crowding_warn`)
- Test: `tests/experiment/test_experiment_ledger.py`

**Interfaces:**
- Produces:
  - `record(row: dict[str, Any], *, root: Path) -> Path` — writes `root/<exp_id>.parquet` (one row).
  - `load_ledger(root: Path) -> pd.DataFrame` — DuckDB read-only glob; empty frame if none.
  - `crowding_warn(family_tag: str, *, root: Path, threshold: int = 5) -> GateResult`

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_ledger.py
from __future__ import annotations

from quant.data.quality import Severity
from quant.experiment.gates import crowding_warn
from quant.experiment.ledger import load_ledger, record


def test_records_accumulate_without_collision(tmp_path) -> None:  # type: ignore[no-untyped-def]
    record({"exp_id": "a", "family": "bab", "sharpe": 0.4}, root=tmp_path)
    record({"exp_id": "b", "family": "bab", "sharpe": 0.9}, root=tmp_path)
    df = load_ledger(tmp_path)
    assert len(df) == 2
    assert set(df["exp_id"]) == {"a", "b"}


def test_load_empty_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert load_ledger(tmp_path).empty


def test_crowding_warn_triggers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for i in range(6):
        record({"exp_id": f"e{i}", "family": "pairs", "sharpe": 0.1}, root=tmp_path)
    assert crowding_warn("pairs", root=tmp_path, threshold=5).severity is Severity.WARN
    assert crowding_warn("fresh", root=tmp_path, threshold=5).severity is Severity.OK
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_ledger.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.experiment.ledger'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/experiment/ledger.py
"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


def record(row: dict[str, Any], *, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exp_id = str(row["exp_id"])
    path = root / f"{exp_id}.parquet"
    pd.DataFrame([row]).to_parquet(path, index=False)
    return path


def load_ledger(root: Path) -> pd.DataFrame:
    files = sorted(Path(root).glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    glob = str(Path(root) / "*.parquet")
    return duckdb.sql(f"SELECT * FROM read_parquet('{glob}')").df()
```

```python
# add to src/quant/experiment/gates.py
from pathlib import Path

from quant.experiment.ledger import load_ledger


def crowding_warn(family_tag: str, *, root: Path, threshold: int = 5) -> GateResult:
    """Advisory: many prior attempts in the same family dilute a 'winner' (program-level)."""
    df = load_ledger(root)
    n = int((df["family"] == family_tag).sum()) if not df.empty and "family" in df else 0
    if n >= threshold:
        return GateResult(
            "crowding",
            Severity.WARN,
            f"{n} prior '{family_tag}' experiments — apply multiple-testing haircut",
            {"family_count": n},
        )
    return GateResult("crowding", Severity.OK, f"{n} prior '{family_tag}'", {"family_count": n})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/experiment/test_experiment_ledger.py -q && uv run ruff check src/quant/experiment/ledger.py && uv run mypy src/quant/experiment/ledger.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/experiment/ledger.py src/quant/experiment/gates.py tests/experiment/test_experiment_ledger.py
git commit -m "feat(experiment): append-only ledger + crowding warn"
```

---

### Task 5: Cleaned, versioned data artifacts

**Files:**
- Create: `src/quant/data/artifacts.py`
- Test: `tests/data/test_artifacts.py`

**Interfaces:**
- Produces:
  - `clean_panel(close: pd.DataFrame, *, max_abs_return: float = 0.5) -> tuple[pd.DataFrame, int]` — removes spike-and-reversal corrupt ticks (NaN the offending cell), returns cleaned panel + count removed.
  - `build_artifact(close: pd.DataFrame, *, name: str, root: Path, extra: dict[str, Any] | None = None) -> dict[str, Any]` — cleans, content-hashes, writes `root/<name>/<hash>.parquet` + `root/<name>/<hash>.manifest.json`, returns manifest.
  - `load_artifact(name: str, version: str, *, root: Path) -> pd.DataFrame`

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_artifacts.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.artifacts import build_artifact, clean_panel, load_artifact


def _panel() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=100, freq="B", tz="UTC")
    return pd.DataFrame({"A": np.linspace(100, 120, 100), "B": np.linspace(50, 60, 100)}, index=idx)


def test_clean_removes_spike_and_reversal_keeps_real_gap() -> None:
    p = _panel()
    p.iloc[50, 0] = p.iloc[49, 0] * 8.0   # corrupt spike...
    p.iloc[51, 0] = p.iloc[49, 0] * 1.001  # ...that reverses next bar
    p.iloc[70, 1] = p.iloc[69, 1] * 1.6   # real one-way earnings gap (no reversal)
    cleaned, n = clean_panel(p)
    assert n >= 1
    assert np.isnan(cleaned.iloc[50, 0])           # corrupt spike removed
    assert not np.isnan(cleaned.iloc[70, 1])       # real gap kept


def test_build_and_load_artifact_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    manifest = build_artifact(_panel(), name="test_uni", root=tmp_path)
    assert "version" in manifest and manifest["n_removed"] >= 0
    loaded = load_artifact("test_uni", manifest["version"], root=tmp_path)
    assert loaded.shape == _panel().shape


def test_version_hash_is_deterministic(tmp_path) -> None:  # type: ignore[no-untyped-def]
    m1 = build_artifact(_panel(), name="u", root=tmp_path)
    m2 = build_artifact(_panel(), name="u", root=tmp_path)
    assert m1["version"] == m2["version"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_artifacts.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.artifacts'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/artifacts.py
"""Cleaned, content-hashed data artifacts. Cleaning happens once here, not per agent.

v1 cleaner = spike-and-reversal removal (kills unadjusted-split corrupt ticks like the
TIE 7213x glitch that manufactured a fake +0.67 Sharpe). Adjusted-close-primary cleaning
(spec §3.3) is a follow-up that requires exposing v8 `adjclose` in YahooChartSource."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def clean_panel(
    close: pd.DataFrame, *, max_abs_return: float = 0.5, reversal_tol: float = 0.5
) -> tuple[pd.DataFrame, int]:
    """NaN out cells whose daily return spikes > max_abs_return AND reverses next bar
    (data glitch signature). One-way jumps of the same size (real earnings gaps) are kept."""
    out = close.copy()
    rets = close.pct_change()
    fwd = close.shift(-1) / close - 1.0
    spike = rets.abs() > max_abs_return
    reversal = (np.sign(rets) != np.sign(fwd)) & (fwd.abs() > reversal_tol)
    bad = spike & reversal
    out = out.mask(bad)
    return out, int(bad.to_numpy().sum())


def build_artifact(
    close: pd.DataFrame, *, name: str, root: Path, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    cleaned, n_removed = clean_panel(close)
    digest = hashlib.sha256(
        pd.util.hash_pandas_object(cleaned.fillna(0.0), index=True).values.tobytes()
    ).hexdigest()[:16]
    out_dir = Path(root) / name
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned.to_parquet(out_dir / f"{digest}.parquet")
    manifest = {
        "name": name,
        "version": digest,
        "built": datetime.now(tz=UTC).isoformat(),
        "rows": int(cleaned.shape[0]),
        "cols": int(cleaned.shape[1]),
        "n_removed": n_removed,
        "cleaner": "spike_and_reversal_v1",
        **(extra or {}),
    }
    (out_dir / f"{digest}.manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def load_artifact(name: str, version: str, *, root: Path) -> pd.DataFrame:
    path = Path(root) / name / f"{version}.parquet"
    df = pd.read_parquet(path)
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index, utc=True)
    return df
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/data/test_artifacts.py -q && uv run ruff check src/quant/data/artifacts.py && uv run mypy src/quant/data/artifacts.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/artifacts.py tests/data/test_artifacts.py
git commit -m "feat(data): cleaned + content-hashed data artifacts (spike-reversal cleaner)"
```

---

### Task 6: `run_experiment` harness

**Files:**
- Create: `src/quant/experiment/harness.py`
- Test: `tests/experiment/test_experiment_harness.py`

**Interfaces:**
- Consumes: `clean`/`load_artifact`, gates (`truncation_invariance_gate`, `data_quality_gate`, `deflated_sharpe_gate`, `crowding_warn`), `purged_embargo_split`, `ledger.record`, `quant.backtest.metrics.compute_metrics`.
- Produces:
  - `@dataclass ExperimentResult(exp_id, verdict, sharpe, gates: list[GateResult], detail: dict)`
  - `run_experiment(signal_fn, close, *, family, lookback, holding, n_trials, ledger_root, periods_per_year=252, fee_bps=5.0, n_folds=5, exp_id=None) -> ExperimentResult`. `signal_fn(close)->weights` (rows sum ≤1, long-only). Verdict is REJECT if any blocking gate FAILs, else PASS.

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_harness.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.harness import ExperimentResult, run_experiment


def _panel(n: int = 800, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx, columns=[f"S{i}" for i in range(cols)],
    )


def momentum_weights(close: pd.DataFrame) -> pd.DataFrame:
    r = close.pct_change(20)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def leaky_weights(close: pd.DataFrame) -> pd.DataFrame:
    top = close.shift(-1).rank(axis=1, ascending=False) <= 2  # peeks ahead
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def test_harness_runs_and_records(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        momentum_weights, _panel(), family="mom", lookback=20, holding=5,
        n_trials=3, ledger_root=tmp_path,
    )
    assert isinstance(res, ExperimentResult)
    assert res.verdict in {"PASS", "REJECT"}
    assert (tmp_path / f"{res.exp_id}.parquet").exists()  # ledgered


def test_harness_rejects_lookahead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        leaky_weights, _panel(), family="mom", lookback=20, holding=5,
        n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates)


def test_harness_rejects_corrupt_data(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = _panel()
    p.iloc[400, 0] = p.iloc[399, 0] * 6.0  # uncleaned spike reaching the harness
    res = run_experiment(
        momentum_weights, p, family="mom", lookback=20, holding=5,
        n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "data_quality" and g.severity.value == "fail" for g in res.gates)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_harness.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.experiment.harness'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/experiment/harness.py
"""run_experiment — the mandatory chokepoint every backtest goes through."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.quality import Severity
from quant.experiment import ledger
from quant.experiment.gates import (
    GateResult,
    crowding_warn,
    data_quality_gate,
    deflated_sharpe_gate,
    truncation_invariance_gate,
)
from quant.experiment.splits import purged_embargo_split

SignalFn = Callable[[pd.DataFrame], pd.DataFrame]


@dataclass
class ExperimentResult:
    exp_id: str
    verdict: str
    sharpe: float
    gates: list[GateResult] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


def _oos_returns(signal_fn: SignalFn, close: pd.DataFrame, embargo: int, n_folds: int, fee: float) -> pd.Series:
    pieces: list[pd.Series] = []
    rets = close.pct_change()
    for train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        window = close.loc[: test.max()]
        w = signal_fn(window).shift(1).reindex(window.index).fillna(0.0)
        w_test = w.loc[test]
        turnover = w_test.diff().abs().sum(axis=1).fillna(0.0)
        port = (w_test * rets.loc[test]).sum(axis=1) - turnover * fee
        pieces.append(port)
    return pd.concat(pieces) if pieces else pd.Series(dtype=float)


def run_experiment(
    signal_fn: SignalFn,
    close: pd.DataFrame,
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    ledger_root: Path,
    periods_per_year: int = 252,
    fee_bps: float = 5.0,
    n_folds: int = 5,
    exp_id: str | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    embargo = max(int(lookback), int(holding))
    fee = fee_bps / 10_000.0
    gates: list[GateResult] = [
        data_quality_gate(close),
        truncation_invariance_gate(signal_fn, close),
    ]

    oos = _oos_returns(signal_fn, close, embargo, n_folds, fee)
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    gates.append(deflated_sharpe_gate(oos, n_trials, periods_per_year=periods_per_year))
    gates.append(crowding_warn(family, root=ledger_root))

    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"

    ledger.record(
        {
            "exp_id": exp_id,
            "family": family,
            "verdict": verdict,
            "sharpe": float(sharpe),
            "lookback": int(lookback),
            "holding": int(holding),
            "n_trials": int(n_trials),
            **{f"gate_{g.name}": g.severity.value for g in gates},
        },
        root=ledger_root,
    )
    return ExperimentResult(exp_id, verdict, float(sharpe), gates, {"max_dd": metrics.max_drawdown})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/experiment/test_experiment_harness.py -q && uv run ruff check src/quant/experiment/harness.py && uv run mypy src/quant/experiment/harness.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Run the full suite + lint + types**

Run: `uv run pytest -q && uv run ruff check src/quant/experiment src/quant/data/artifacts.py tests/test_experiment_*.py tests/data/test_artifacts.py && uv run mypy src/quant/experiment src/quant/data/artifacts.py`
Expected: all pass; ruff clean; mypy Success (pre-existing alpaca/grid/config errors unchanged).

- [ ] **Step 6: Commit**

```bash
git add src/quant/experiment/harness.py tests/experiment/test_experiment_harness.py
git commit -m "feat(experiment): run_experiment chokepoint harness"
```

---

## Self-Review

**Spec coverage:**
- Q1 mandatory chokepoint → Task 6 `run_experiment` ✓
- Q2 harness owns pipeline, agent gives signal fn → Task 6 (`signal_fn(close)->weights`) ✓
- Q3 cleaned + versioned artifact → Task 5 (`clean_panel`/`build_artifact`/`load_artifact`) ✓ — **deviation:** v1 cleaner is spike-and-reversal on raw close, not adjusted-close-primary; adjusted-close deferred (needs YahooChartSource v8 `adjclose`), noted in artifacts.py docstring.
- Q4 leakage gates → Task 1 (truncation) + Task 3 (purged/embargo, wired in Task 6) ✓
- Q5 append-only ledger → Task 4 ✓
- Q6 DSR block + crowding warn → Task 2 + Task 4 ✓
- Q7 execution deferred → harness uses flat `fee_bps` + turnover only ✓ (impact/borrow not built, per deferral)
- Q8 artifact distribution / committed ledger → ledger writes parquet into a root the caller commits; bulk artifacts gitignored (Global Constraints) ✓

**Placeholder scan:** no TBD/TODO; every code step has complete code. ✓

**Type consistency:** `GateResult`, `Severity`, `signal_fn(close)->weights`, `load_artifact(name, version, root)`, `record(row, root)` consistent across tasks. ✓

**Known v1 simplifications (surfaced, not hidden):** strategy declares lookback/holding/family as `run_experiment` params (not ABC attributes yet); adjusted-close cleaning deferred; DSR benchmark uses an analytic null SD rather than retained per-trial Sharpes; harness drives a single `signal_fn` (param-grid sweep loop that feeds `n_trials` lands when the first multi-param strategy needs it).
