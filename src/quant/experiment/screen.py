"""screen — the research-gate factor-screening funnel (qs-kuuy.3).

The peer of :mod:`quant.experiment.battery`. Seven hand-written ``research/*`` scripts
(``library_battery`` / ``seeds_battery`` / ``alpha_factory`` / ``p3_gate_cn`` /
``alpha_jungle_mine_e2e`` / ``crossmodal_jungle_smoke`` / ``qlib_vault_showcase``) each
re-implement the SAME loop: a pool of factor recipes → (optional) rank-IC prescreen →
direction pick → ``vault.save_factor`` → ``gate_vault_factor`` (the RESEARCH gate over a
cross-sectional factor panel) → ledger, idempotent by ``exp_id``. This module is that loop,
once, behind :func:`screen_pool`.

Honest boundary vs :func:`quant.experiment.battery.run_batch`:

- ``screen_pool`` runs the **research gate only** (``gate_vault_factor`` → ``run_experiment``)
  over a **cross-sectional factor panel** — cheap, no execution/NautilusTrader. It is an
  upper-bound read: which factors clear the honest research gate. It does NOT confirm anything.
- ``run_batch`` runs the **dual gate** (``promote``) over ``Candidate`` strategies and mints
  sealed :class:`~quant.experiment.battery.Confirmed` tokens. The natural pipeline is
  ``screen_pool`` (screen a big pool) → promote the survivors → ``run_batch`` confirmed set.

Both share the ONE correctness brand that matters — the honest Deflated-Sharpe charge:
``screen_pool`` charges every factor's DSR with :func:`~quant.experiment.battery.charge_batch`
over the whole pool (x2 when direction is searched), so a 77-indicator pool can never be
laundered as ``n_trials=1``. That is the disaster (qs-ctdi) these scripts each had to remember
by hand; here it is derived from ``len(recipes)`` and unspoofable.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, final

import numpy as np
import pandas as pd

from quant import vault
from quant.experiment.battery import HonestTrials, charge_batch
from quant.experiment.vault_gate import gate_vault_factor

# --------------------------------------------------------------- pool entry


@final
@dataclass(frozen=True)
class FactorRecipe:
    """One entry in a screening pool: how to compute a wide factor panel + its identity.

    ``compute`` is the ONLY thing that varies across the seven scripts (ta ``compute_ta`` /
    formulaic ``compile_formula`` / qlib panel / crossmodal signal) — a
    ``panels -> wide factor DataFrame`` callable. ``fixed_direction=True`` means the recipe
    carries its own sign (a formulaic seed), so direction is NOT searched for it."""

    id: str
    name: str
    family: str
    compute: Callable[[dict[str, pd.DataFrame]], pd.DataFrame]
    source: str = ""
    recipe: str = ""
    fixed_direction: bool = False


# --------------------------------------------------------------- results


@final
@dataclass(frozen=True)
class ScreenResult:
    """One factor that cleared the (optional) IC prescreen and went through the research gate."""

    exp_id: str
    name: str
    family: str
    verdict: str  # "PASS" | "REJECT" from the research gate
    sharpe: float
    rank_ic: float
    direction: str  # "long" | "flip"
    honest_trials: HonestTrials


@final
@dataclass(frozen=True)
class ScreenReport:
    """What :func:`screen_pool` returns. ``honest_trials`` is the DSR charge for the WHOLE
    pool; ``skipped`` records every factor dropped BEFORE the gate (compute error / timeout /
    below IC) with its reason — a silent truncation would read as 'screened everything'."""

    market: str
    honest_trials: HonestTrials
    scored: tuple[ScreenResult, ...]
    skipped: tuple[tuple[str, str], ...]  # (name, reason)

    @property
    def passed(self) -> list[ScreenResult]:  # derived — deletion test: not stored state
        return [r for r in self.scored if r.verdict == "PASS"]


# --------------------------------------------------------------- IC prescreen


def rank_ic(factor: pd.DataFrame, close: pd.DataFrame, fwd: int) -> float:
    """Mean daily cross-sectional Spearman IC of ``factor`` vs the ``fwd``-day forward return.
    The cheap prescreen that keeps a pathological pool from paying the full gate on noise."""
    fwd_ret = close.shift(-fwd).div(close).sub(1)
    daily = factor.rank(axis=1).corrwith(fwd_ret.rank(axis=1), axis=1)
    return float(daily.mean())


# --------------------------------------------------------------- the funnel


def screen_pool(
    recipes: list[FactorRecipe],
    panels: dict[str, pd.DataFrame],
    *,
    market: str,
    ledger_root: Path,
    exp_id_prefix: str,
    ic_threshold: float | None = None,
    fwd: int = 5,
    holding: int = 21,
    frac: float = 0.2,
    long_short: bool = True,
    ascending: bool = False,
    search_direction: bool = False,
    external_search: int = 0,
    vault_root: Path | None = None,
    progress: Callable[[str], None] | None = None,
    **experiment_kwargs: Any,
) -> ScreenReport:
    """Screen a pool of factor recipes through the honest research gate; return a scoreboard.

    The deep entry the seven ``research/*`` scripts collapse into. For each recipe: compute the
    wide factor panel, (optionally) reject on ``|rank_ic| < ic_threshold``, pick direction (by
    IC sign unless ``fixed_direction``), rank-pct normalise, persist to the vault, and run
    ``gate_vault_factor`` (research gate) with the pool-wide honest DSR charge. Idempotent: an
    ``exp_id`` already in the ledger is skipped, so a re-run only fills gaps.

    ``search_direction`` charges the pool x2 (direction is part of the search); ``external_search``
    is an honest over-charge for upstream distillation (see :func:`charge_batch`). ``progress``
    (default quiet) receives one formatted line per result/skip for live streaming on long runs.
    ``experiment_kwargs`` (e.g. ``construct`` for a market-structure book) forwards to the gate.
    """
    honest = charge_batch(
        len(recipes), direction_search=search_direction, external_search=external_search
    )
    close = panels["close"]
    say = progress or (lambda _msg: None)

    try:
        from quant.experiment.ledger import load_ledger

        done = set(load_ledger(ledger_root).get("exp_id", []))
    except Exception:
        done = set()

    market_short = market.split(".")[0]
    scored: list[ScreenResult] = []
    skipped: list[tuple[str, str]] = []

    for rec in recipes:
        exp_id = f"{exp_id_prefix}_{market_short}_{rec.id}"
        if exp_id in done:
            continue
        try:
            factor = rec.compute(panels)
        except Exception as exc:  # compute error / timeout — report, never silently drop
            skipped.append((rec.name, f"{type(exc).__name__}: {exc}"))
            say(f"SKIP  {rec.name}: {type(exc).__name__}: {exc}")
            continue

        ic = rank_ic(factor, close, fwd)
        if ic_threshold is not None and (not np.isfinite(ic) or abs(ic) < ic_threshold):
            skipped.append((rec.name, f"below IC {abs(ic):.4f}<{ic_threshold}"))
            continue

        flip = (not rec.fixed_direction) and search_direction and ic < 0
        direction = "flip" if flip else "long"
        directed = (-factor if flip else factor).rank(axis=1, pct=True)
        long_fmt = (
            directed.rename_axis(index="datetime", columns="instrument")
            .stack()
            .rename("value")
            .reset_index()
        )
        try:
            vault.save_factor(
                long_fmt,
                vault.FactorMeta(
                    factor_id=exp_id,
                    name=rec.name,
                    family=rec.family,
                    source=rec.source or f"screen_pool({exp_id_prefix})",
                    recipe=rec.recipe or f"{rec.name} [{direction}] rank_pct",
                    metrics={"rank_ic": round(abs(ic), 5)},
                    extra={"n_candidates": int(honest), "direction": direction},
                ),
                root=vault_root,
                overwrite=True,
            )
            res = gate_vault_factor(
                exp_id,
                {"close": close},
                ledger_root=ledger_root,
                vault_root=vault_root,
                lookback=fwd,
                holding=holding,
                frac=frac,
                long_short=long_short,
                ascending=ascending,
                n_trials=int(honest),
                market=market,
                exp_id=exp_id,
                **experiment_kwargs,
            )
        except Exception as exc:
            skipped.append((rec.name, f"gate failed: {type(exc).__name__}: {exc}"))
            say(f"FAIL  {exp_id}: {type(exc).__name__}: {exc}")
            continue

        result = ScreenResult(
            exp_id=exp_id,
            name=rec.name,
            family=rec.family,
            verdict=res.verdict,
            sharpe=float(res.sharpe),
            rank_ic=float(ic),
            direction=direction,
            honest_trials=honest,
        )
        scored.append(result)
        done.add(exp_id)
        say(f"{res.verdict:6s} {exp_id:44s} ic={ic:+.4f} sharpe={res.sharpe:+.2f}")

    return ScreenReport(
        market=market,
        honest_trials=honest,
        scored=tuple(scored),
        skipped=tuple(skipped),
    )
