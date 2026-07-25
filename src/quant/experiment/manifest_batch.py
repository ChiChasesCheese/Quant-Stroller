"""manifest_batch — FactorRecipe list → BookCandidate → run_batch (qs-pdt5).

Deepens the seam above :func:`~quant.experiment.battery.run_batch`: a declarative
pool (same grain as ``screen_pool`` / ``research.strategies``) becomes dual-gate
candidates with quantile weights matching :func:`~quant.experiment.vault_gate.panel_signal`.

``confirmed`` ≠ ``deployable``. No ``DryRunReady`` seal.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from quant.experiment.batch_adapt import _bars_from_close, _HoldOpen
from quant.experiment.battery import BatchReport, HonestTrials, run_batch
from quant.experiment.promotion import BookCandidate, Candidate
from quant.experiment.screen import FactorRecipe, rank_ic
from quant.experiment.vault_gate import panel_signal


def _liquidity_keep(panels: dict[str, pd.DataFrame], max_names: int | None) -> list[Any]:
    close = panels["close"]
    if max_names is None or max_names >= close.shape[1]:
        return list(close.columns)
    if "volume" in panels:
        liq = (panels["volume"] * close).mean().sort_values(ascending=False)
    else:
        liq = close.notna().sum().sort_values(ascending=False)
    return list(liq.head(max_names).index)


def recipes_to_book_candidates(
    recipes: list[FactorRecipe],
    panels: dict[str, pd.DataFrame],
    *,
    market: str,
    frac: float = 0.2,
    long_short: bool = True,
    search_direction: bool = False,
    fwd: int = 5,
    max_names: int | None = 40,
) -> list[BookCandidate]:
    """Materialize each recipe as a :class:`BookCandidate` for ``run_batch``.

    When ``search_direction`` is True, flip the factor if sample rank-IC vs ``fwd``-day
    forward returns is negative (same rule as ``screen_pool``). Callers that flip here
    must pass ``direction_search=True`` into :func:`run_manifest_batch` / ``run_batch``
    so DSR is charged x2.
    """
    if not recipes:
        return []
    keep = _liquidity_keep(panels, max_names)
    close = panels["close"][keep]
    bundle = {"close": close}
    strat = _HoldOpen()
    bbc = {str(c): _bars_from_close(close, str(c)) for c in close.columns}
    first = next(iter(bbc))
    out: list[BookCandidate] = []
    for rec in recipes:
        factor = rec.compute(panels).reindex(columns=keep)
        flip = False
        if search_direction and not rec.fixed_direction:
            ic = rank_ic(factor, close, fwd)
            flip = bool(pd.notna(ic) and ic < 0)
        directed = -factor if flip else factor
        sig = panel_signal(directed, frac=frac, long_short=long_short, ascending=False)
        w = sig(bundle)
        out.append(
            BookCandidate(
                name=rec.name,
                signal_fn=sig,
                strategy=strat,
                bundle=bundle,
                bars=bbc[first],
                symbol=f"{market}.{first}",
                weights=w,
                bars_by_code=bbc,
                market=market,
            )
        )
    return out


def run_manifest_batch(
    recipes: list[FactorRecipe],
    panels: dict[str, pd.DataFrame],
    *,
    family: str,
    ledger_root: Path,
    market: str,
    direction_search: bool = False,
    frac: float = 0.2,
    long_short: bool = True,
    fwd: int = 5,
    max_names: int | None = 40,
    **promote_kwargs: Any,
) -> BatchReport:
    """Declarative recipes → dual-gate :class:`BatchReport`.

    Empty ``recipes`` → empty report with ``honest_trials=0`` (no ``charge_batch``).
    Non-empty path uses :func:`~quant.experiment.battery.run_batch` so DSR is derived
    from campaign size (x2 if ``direction_search``).
    """
    if not recipes:
        return BatchReport(
            family=family,
            honest_trials=HonestTrials(0),
            scoreboard=(),
            confirmed=(),
        )
    cands: list[Candidate] = list(
        recipes_to_book_candidates(
            recipes,
            panels,
            market=market,
            frac=frac,
            long_short=long_short,
            search_direction=direction_search,
            fwd=fwd,
            max_names=max_names,
        )
    )
    return run_batch(
        cands,
        family=family,
        ledger_root=ledger_root,
        direction_search=direction_search,
        **promote_kwargs,
    )


__all__ = ["recipes_to_book_candidates", "run_manifest_batch"]
