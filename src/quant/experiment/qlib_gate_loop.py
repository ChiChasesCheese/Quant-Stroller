"""qlib mine survivors → ``gate_vault_factor`` → ledger (unattended cron loop).

Wave ``qs-1yp.22``. Distinct from jungle autoloop (``qs-1yp.4``), zoo
``run_queue`` (``qs-1xb``), and RD-Agent (``qs-g6c``): this loop only consumes
``quant.vault`` factors produced by ``qlab pipeline`` / ``qlab mine``, then
re-enters the honest funnel via :func:`~quant.experiment.vault_gate.gate_vault_factor`.

``n_trials`` always comes from the mining run's ``n_candidates`` meta (Deflated
Sharpe pays for the whole search). There is no skip-gates / force-verdict path —
dry-run only *plans* the work; wet runs always call ``gate_vault_factor``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant import vault
from quant.experiment.harness import ExperimentResult
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import gate_vault_factor

SYNTHETIC_RECIPE_NAME = "synhermetic"
DEFAULT_LOOKBACK = 20
DEFAULT_HOLDING = 21


@dataclass(frozen=True)
class GatePlanItem:
    """One vault factor scheduled for the gated funnel."""

    factor_id: str
    n_trials: int
    exp_id: str
    ascending: bool
    lookback: int
    family: str


@dataclass
class GateLoopResult:
    """Outcome of one unattended loop pass."""

    planned: list[GatePlanItem]
    results: list[ExperimentResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # exp_ids already in ledger
    dry_run: bool = False


def _auto_ascending(meta: vault.FactorMeta) -> bool:
    """Negative Rank IC → long the low-score leg (A-share / low-vol style)."""
    raw = meta.metrics.get("rank_ic", meta.metrics.get("ic"))
    if raw is None:
        return False
    try:
        return float(raw) < 0.0
    except (TypeError, ValueError):
        return False


def _n_trials(meta: vault.FactorMeta) -> int:
    return int(meta.extra.get("n_candidates", 1))


def _default_exp_id(factor_id: str) -> str:
    return f"qlib_gate_{factor_id}"


def plan_vault_gates(
    *,
    vault_root: Path | None = None,
    factor_ids: Sequence[str] | None = None,
    lookback: int = DEFAULT_LOOKBACK,
    ascending: bool | None = None,
    family: str | None = None,
    exp_id_prefix: str = "qlib_gate_",
) -> list[GatePlanItem]:
    """List vault factors and resolve honest ``n_trials`` from mine meta."""
    listing = vault.list_factors(root=vault_root)
    if listing.empty:
        return []
    ids = list(factor_ids) if factor_ids is not None else list(listing["factor_id"])
    planned: list[GatePlanItem] = []
    for fid in ids:
        _, meta = vault.load_factor(fid, root=vault_root)
        use_asc = _auto_ascending(meta) if ascending is None else ascending
        fam = family if family is not None else f"vault_{meta.family or meta.name}"
        planned.append(
            GatePlanItem(
                factor_id=fid,
                n_trials=_n_trials(meta),
                exp_id=f"{exp_id_prefix}{fid}",
                ascending=use_asc,
                lookback=int(meta.extra.get("lookback", lookback)),
                family=fam,
            )
        )
    return planned


def run_qlib_gate_loop(
    bundle: dict[str, pd.DataFrame],
    *,
    ledger_root: Path,
    vault_root: Path | None = None,
    factor_ids: Sequence[str] | None = None,
    dry_run: bool = False,
    lookback: int = DEFAULT_LOOKBACK,
    holding: int = DEFAULT_HOLDING,
    long_short: bool = True,
    ascending: bool | None = None,
    family: str | None = None,
    skip_ledgered: bool = True,
    persist_strategy: bool = True,
    **experiment_kwargs: Any,
) -> GateLoopResult:
    """Gate vault factors through ``gate_vault_factor``; dry-run plans only.

    Never bypasses research gates. ``n_trials`` is taken from each factor's mine
    meta inside ``gate_vault_factor`` (``n_candidates``); the plan mirrors that count
    for cron visibility.
    """
    planned = plan_vault_gates(
        vault_root=vault_root,
        factor_ids=factor_ids,
        lookback=lookback,
        ascending=ascending,
        family=family,
    )
    skipped: list[str] = []
    pending = planned
    if skip_ledgered:
        try:
            done = set(load_ledger(ledger_root).get("exp_id", []))
        except Exception:
            done = set()
        pending = []
        for item in planned:
            if item.exp_id in done:
                skipped.append(item.exp_id)
            else:
                pending.append(item)

    if dry_run:
        return GateLoopResult(planned=pending, results=[], skipped=skipped, dry_run=True)

    results: list[ExperimentResult] = []
    for item in pending:
        res = gate_vault_factor(
            item.factor_id,
            bundle,
            ledger_root=ledger_root,
            vault_root=vault_root,
            lookback=item.lookback,
            holding=holding,
            long_short=long_short,
            ascending=item.ascending,
            n_trials=item.n_trials,
            family=item.family,
            persist_strategy=persist_strategy,
            exp_id=item.exp_id,
            **experiment_kwargs,
        )
        results.append(res)
    return GateLoopResult(planned=pending, results=results, skipped=skipped, dry_run=False)


def seed_synthetic_vault(
    close: pd.DataFrame,
    *,
    vault_root: Path,
    n_candidates: int = 3,
    recipe_name: str = SYNTHETIC_RECIPE_NAME,
) -> list[str]:
    """Persist a tiny hermetic vault campaign (no qlib / fornax).

    Mimics ``qlab mine`` provenance: every survivor carries the same
    ``n_candidates`` so DSR pays for the synthetic search size.
    """
    specs = (
        ("mom20", close.pct_change(20, fill_method=None), 0.03),
        ("rev5", -close.pct_change(5, fill_method=None), -0.02),
        ("vol20", close.pct_change(1, fill_method=None).rolling(20).std(), -0.04),
    )
    ids: list[str] = []
    for name, panel, rank_ic in specs[:n_candidates]:
        long = (
            panel.rename_axis(index="datetime", columns="instrument")
            .stack()
            .rename("value")
            .reset_index()
        )
        fid = f"{recipe_name}__{name}"
        vault.save_factor(
            long,
            vault.FactorMeta(
                factor_id=fid,
                name=name,
                family="qlib_expr",
                source="qlib",
                universe="synthetic_hermetic",
                metrics={"rank_ic": float(rank_ic)},
                extra={"n_candidates": n_candidates},
            ),
            root=vault_root,
            overwrite=True,
        )
        ids.append(fid)
    return ids


def make_synthetic_close(*, n: int = 400, k: int = 6, seed: int = 11) -> pd.DataFrame:
    """Deterministic close panel for hermetic dry-runs / tests."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=n)
    cols = [f"S{i}" for i in range(k)]
    rets = rng.normal(0.0003, 0.012, (n, k))
    return pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=cols)
