"""Parameter sweep with the multiple-testing haircut baked in.

freqtrade's ``hyperopt`` searches a parameter grid to maximize a metric — the canonical
overfitting machine (see ``docs/deep/parameters-and-hyperopt.md``). This sweep runs the
*same* grid search, but with one non-negotiable difference: **every single run is charged
the full size of the search as ``n_trials``** in ``run_experiment``'s deflated-Sharpe gate.

So the significance bar rises mechanically with how hard you looked: a 6-point grid means
every combo must clear the ``n_trials=6`` deflation, a 600-point grid means ``n_trials=600``.
You cannot quietly try 50 combinations and report the best one as if you had tried once —
the haircut is wired into the call, not left on the honour system. ``best()`` then refuses
to crown a "winner" unless the top-ranked combo actually survived that bar.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.data.quality import Severity
from quant.experiment.gates import GateResult
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history, record
from quant.experiment.overfitting import probability_of_backtest_overfitting

_PLATEAU_MIN_RATIO = 0.5


def sweep(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: LedgerRoot | Path | str,
    **run_kwargs: Any,
) -> pd.DataFrame:
    """Run ``run_experiment`` over the Cartesian product of ``grid``, charging every run
    ``n_trials == grid size`` so multiple testing is accounted for mechanically.

    For each combo: build the signal via ``signal_factory(**params)``, run it through the
    mandatory gated chokepoint, and emit one row (the params + verdict + sharpe + the failing
    gate names + the ``n_trials`` it was charged). The frame is sorted by Sharpe descending.

    ``run_kwargs`` is forwarded to ``run_experiment`` (e.g. ``fee_bps``, ``n_folds``,
    ``periods_per_year``, ``construct``); ``n_trials`` and ``exp_id`` are set by the sweep and
    must not be supplied.
    """
    frame, _ = _run_grid(
        signal_factory,
        bundle,
        grid=grid,
        family=family,
        lookback=lookback,
        holding=holding,
        ledger_root=ledger_root,
        **run_kwargs,
    )
    return frame


def _run_grid(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: LedgerRoot | Path | str,
    **run_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, pd.Series]]:
    """Run the grid once; return the ranked frame AND each config's OOS return stream
    (keyed by exp_id) so callers can compute sweep-level diagnostics like PBO."""
    keys = list(grid)
    combos = [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(grid[k] for k in keys))
    ]
    grid_size = len(combos)
    # Cross-round memory (cumulative DSR): prior trials this family already spent are added
    # ONCE to the pre-registered grid budget, and per-run ledger accumulation is disabled so
    # points inside this sweep don't double-charge each other (the grid budget already counts
    # every point). Fresh ledgers → prior = 0 → behavior unchanged.
    prior_trials, _ = family_history(ledger_root, family)
    charged = grid_size + prior_trials

    rows: list[dict[str, Any]] = []
    returns: dict[str, pd.Series] = {}
    for i, params in enumerate(combos):
        signal_fn = signal_factory(**params)
        result = run_experiment(
            signal_fn,
            bundle,
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=charged,  # the honest haircut: N = search size + the family's history
            ledger_root=ledger_root,
            exp_id=f"{family}_{i}",
            use_ledger_trials=False,
            **run_kwargs,
        )
        failing = [g.name for g in result.gates if g.severity is Severity.FAIL]
        returns[result.exp_id] = result.detail["oos_returns"]
        rows.append(
            {
                **params,
                "exp_id": result.exp_id,
                "verdict": result.verdict,
                "sharpe": result.sharpe,
                "n_trials": grid_size,
                "failing_gate": ",".join(failing),
            }
        )

    frame = pd.DataFrame(rows).sort_values("sharpe", ascending=False).reset_index(drop=True)
    gate = _plateau_gate(frame, grid=grid)
    _annotate_plateau(frame, gate)
    _record_plateau(frame, ledger_root=ledger_root)
    return frame, returns


def sweep_and_pbo(
    signal_factory: Callable[..., SignalFn],
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: LedgerRoot | Path | str,
    n_splits: int = 16,
    **run_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, object]]:
    """Like :func:`sweep`, but also returns the sweep's **Probability of Backtest Overfitting**.

    DSR (charged per run inside the sweep) discounts the single best Sharpe by the grid size;
    PBO asks the complementary question of the whole grid — how often the in-sample-best combo
    lands below the median out-of-sample. Returns ``(ranked_frame, pbo_report)``."""
    frame, returns = _run_grid(
        signal_factory,
        bundle,
        grid=grid,
        family=family,
        lookback=lookback,
        holding=holding,
        ledger_root=ledger_root,
        **run_kwargs,
    )
    matrix = pd.DataFrame(returns).dropna(how="any")
    if matrix.shape[1] < 2:
        report: dict[str, object] = {
            "pbo": float("nan"),
            "n_splits": 0,
            "n_configs": int(matrix.shape[1]),
        }
        return frame, _with_plateau_report(report, frame)
    report = probability_of_backtest_overfitting(matrix, n_splits=n_splits)
    return frame, _with_plateau_report(report, frame)


def _plateau_gate(
    frame: pd.DataFrame,
    *,
    grid: dict[str, list[Any]],
    min_ratio: float = _PLATEAU_MIN_RATIO,
) -> GateResult:
    """Advisory grid-shape diagnostic around the best Sharpe.

    ``plateau_ratio`` is the mean Sharpe of the Chebyshev-1 neighbors around the best
    parameter cell divided by the best Sharpe. A low value means the sweep found a spike
    rather than a broad plateau. This is WARN-only: it never participates in verdicts.

    The gate declines to measure on several shapes (all-negative grid, single cell, no finite
    Sharpe, ...). A bare NaN ratio made those indistinguishable from a diagnostic that never
    ran — two published sweeps carried ``plateau_ratio = NaN`` on every row with no trace of
    why — so ``plateau_reason`` always names the branch that produced the number.
    """
    empty_detail = {
        "plateau_ratio": float("nan"),
        "neighbor_mean_sharpe": float("nan"),
        "best_sharpe": float("nan"),
        "n_neighbors": 0,
        "min_ratio": float(min_ratio),
        "plateau_reason": "measured",
    }
    if frame.empty:
        return GateResult(
            "plateau",
            Severity.OK,
            "empty grid; plateau skipped",
            {**empty_detail, "plateau_reason": "empty_grid"},
        )
    keys = list(grid)
    if not keys:
        return GateResult(
            "plateau",
            Severity.OK,
            "no parameter axes; plateau skipped",
            {**empty_detail, "plateau_reason": "no_parameter_axes"},
        )

    sharpes = pd.to_numeric(frame["sharpe"], errors="coerce")
    if sharpes.dropna().empty:
        # all-NaN grid: idxmax would raise — an advisory WARN gate must never kill a sweep.
        return GateResult(
            "plateau",
            Severity.OK,
            "no finite Sharpe values; plateau skipped",
            {**empty_detail, "plateau_reason": "no_finite_sharpe"},
        )
    best_label = sharpes.idxmax()
    best_idx = int(sharpes.index.get_loc(best_label))
    best = frame.loc[best_label]
    best_sharpe = float(best["sharpe"])
    detail = {
        **empty_detail,
        "best_sharpe": best_sharpe,
        "best_exp_id": str(best.get("exp_id", "")),
    }
    if not np.isfinite(best_sharpe) or best_sharpe <= 0:
        # dividing a neighbor mean by a non-positive best flips the ratio's sign — undefined,
        # not zero. Say so explicitly instead of emitting a bare NaN.
        return GateResult(
            "plateau",
            Severity.OK,
            "best Sharpe is not positive; plateau ratio not meaningful",
            {**detail, "plateau_reason": "best_sharpe_not_positive"},
        )

    positions = [_grid_position(row, grid=grid, keys=keys) for _, row in frame.iterrows()]
    best_pos = positions[best_idx]
    neighbor_mask = [
        0 < max(abs(pos[i] - best_pos[i]) for i in range(len(keys))) <= 1 for pos in positions
    ]
    neighbors = frame.loc[neighbor_mask, "sharpe"]
    n_neighbors = len(neighbors)
    if n_neighbors == 0:
        return GateResult(
            "plateau",
            Severity.OK,
            "no Chebyshev-1 neighbors; plateau skipped",
            {**detail, "n_neighbors": 0, "plateau_reason": "no_neighbors"},
        )

    neighbor_mean = float(pd.to_numeric(neighbors, errors="coerce").mean())
    ratio = float(neighbor_mean / best_sharpe)
    detail = {
        **detail,
        "plateau_ratio": ratio,
        "neighbor_mean_sharpe": neighbor_mean,
        "n_neighbors": n_neighbors,
    }
    if ratio < min_ratio:
        return GateResult(
            "plateau",
            Severity.WARN,
            f"best Sharpe is a spike: neighbor mean {neighbor_mean:.2f} "
            f"= {ratio:.2f}x best (need >= {min_ratio:g}x)",
            detail,
        )
    return GateResult(
        "plateau",
        Severity.OK,
        f"best Sharpe sits on a plateau: neighbor mean {neighbor_mean:.2f} = {ratio:.2f}x best",
        detail,
    )


def _grid_position(
    row: pd.Series, *, grid: dict[str, list[Any]], keys: list[str]
) -> tuple[int, ...]:
    positions: list[int] = []
    for key in keys:
        value = row[key]
        axis = grid[key]
        for idx, candidate in enumerate(axis):
            if value == candidate:
                positions.append(idx)
                break
        else:  # pragma: no cover - sweep frames are built from the grid; this catches misuse.
            raise ValueError(f"row value {value!r} for {key!r} is not present in the grid")
    return tuple(positions)


def _annotate_plateau(frame: pd.DataFrame, gate: GateResult) -> None:
    frame["plateau_ratio"] = float(gate.detail["plateau_ratio"])
    frame["gate_plateau"] = gate.severity.value
    frame["plateau_reason"] = str(gate.detail["plateau_reason"])


def _record_plateau(frame: pd.DataFrame, *, ledger_root: LedgerRoot | Path | str) -> None:
    """Backfill sweep-level plateau diagnostics onto each run's ledger row.

    ``ledger_root`` is coerced before it is used as a directory: every other ledger entry
    point (``record``, ``family_history``, ``run_experiment``) accepts a
    :class:`~quant.experiment.ledger.LedgerRoot`, and handing the *canonical* root to
    ``sweep`` — which is what a real research script does — used to reach this line as a
    ``LedgerRoot`` and die on ``LedgerRoot / str``. Coercing here keeps the accepted type
    the same across the whole ledger surface instead of making ``sweep`` the one call that
    silently demands a bare path."""
    root = LedgerRoot.coerce(ledger_root)
    for _, row in frame.iterrows():
        exp_id = str(row["exp_id"])
        path = root.path / f"{exp_id}.parquet"
        if not path.exists():
            continue
        stored = pd.read_parquet(path)
        if stored.empty:
            continue
        updated = stored.iloc[0].to_dict()
        updated["plateau_ratio"] = float(row["plateau_ratio"])
        updated["gate_plateau"] = str(row["gate_plateau"])
        # `plateau_reason` is newer than the other two. A caller holding a frame written before
        # it existed must not crash on the backfill -- production code that KeyErrors on a
        # column added after it was written turns schema evolution into an outage.
        if "plateau_reason" in row.index:
            updated["plateau_reason"] = str(row["plateau_reason"])
        record(updated, root=root)


def _with_plateau_report(report: dict[str, object], frame: pd.DataFrame) -> dict[str, object]:
    out = dict(report)
    if frame.empty or "plateau_ratio" not in frame:
        out["plateau_ratio"] = float("nan")
        out["gate_plateau"] = Severity.OK.value
        out["plateau_reason"] = "empty_grid"
        return out
    out["plateau_ratio"] = float(frame["plateau_ratio"].iloc[0])
    out["gate_plateau"] = str(frame["gate_plateau"].iloc[0])
    out["plateau_reason"] = str(frame["plateau_reason"].iloc[0])
    return out


def best(results: pd.DataFrame) -> pd.Series | None:
    """The top-ranked combo IF it actually PASSED, else ``None``.

    ``results`` is the (Sharpe-descending) frame from :func:`sweep`. We return the highest-Sharpe
    row only when its verdict is ``"PASS"``; otherwise ``None`` — "nothing survived the haircut".
    Note the discipline: you don't get to reach past a rejected headline for a passing combo
    further down (that would be winner's-curse cherry-picking).
    """
    if results.empty:
        return None
    top = results.iloc[0]
    return top if top["verdict"] == "PASS" else None
