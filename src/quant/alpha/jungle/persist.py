"""The miner -> vault seam: persist a mined zoo as research artifacts.

The repo's documented funnel — implemented twice before this package existed
(``qlib_lab/src/qlab/mine.py``, ``research/alpha_factory.py``) — is::

    miner -> vault.save_factor(meta.extra["n_candidates"]=...) -> gate_vault_factor -> ledger

Our first jungle run bypassed it: :func:`~quant.alpha.jungle.mcts.mine` returned an
in-memory zoo, the e2e script gated it directly, and the multiple-testing count existed
only as ``--iterations 150`` on a command line. That run was honest *because a human typed
the number correctly* — which is not a property, it is luck. This module moves the bill onto
the artifact: every saved factor carries ``extra["n_candidates"]``, and
``gate_vault_factor`` reads it back as the DSR's ``n_trials`` without anyone re-typing it.

What each artifact carries and why:

* ``recipe`` — the formula string. The artifact is reproducible from panels alone.
* ``extra["n_candidates"]`` — the whole search's size. A miner is a machine for
  manufacturing multiple-testing bias; the survivor carries its own bill.
* ``metrics["rank_ic"]`` — SIGNED. The zoo scores ``|IC|`` (a downstream model learns the
  sign) but a directional book must pick one; ``sign(rank_ic)`` is the trade direction and
  maps onto ``gate_vault_factor(ascending=...)``.

Free side effects of using the seam: the factor appears in the unified catalog via its
``vault_entries`` loader, and gating writes the strategy level back for factor <-> strategy
provenance in both directions.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from quant import vault
from quant.alpha.jungle.dsl import evaluate, with_vwap
from quant.alpha.jungle.zoo import AlphaZoo

_FACTOR_COLS = ["datetime", "instrument", "value"]


def formula_factor_id(formula: str, *, prefix: str = "jungle") -> str:
    """Deterministic vault id for a formula — re-running a mine overwrites, never duplicates."""
    digest = hashlib.sha1(formula.encode()).hexdigest()[:10]
    return f"{prefix}_{digest}"


def save_zoo(
    zoo: AlphaZoo,
    panels: dict[str, pd.DataFrame],
    fwd: pd.DataFrame,
    *,
    n_candidates: int,
    universe: str = "",
    prefix: str = "jungle",
    vault_root: Path | None = None,
) -> list[str]:
    """Persist every zoo entry as a vault factor carrying its search provenance.

    ``n_candidates`` is the WHOLE search's candidate count (the paper's "search count"),
    not the zoo size — it becomes ``gate_vault_factor``'s default ``n_trials``, so the
    Deflated Sharpe pays for every formula the search looked at.

    Returns the factor ids, ordered like ``zoo.entries()`` (most effective first).
    """
    resolved = with_vwap(panels)
    fwd_ranked = fwd.rank(axis=1)
    ids: list[str] = []
    for entry in zoo.entries():
        factor = evaluate(entry.formula, resolved)
        # Signed rank-IC: the direction a book would trade this in.
        ic = float(factor.rank(axis=1).corrwith(fwd_ranked, axis=1).mean())
        idx = factor.index
        start = str(idx.min().date()) if len(idx) else ""
        end = str(idx.max().date()) if len(idx) else ""
        long = (
            factor.stack()
            .rename("value")
            .rename_axis(["datetime", "instrument"])
            .reset_index()[_FACTOR_COLS]
        )
        fid = formula_factor_id(entry.formula, prefix=prefix)
        vault.save_factor(
            long,
            vault.FactorMeta(
                factor_id=fid,
                name=entry.formula,
                family=prefix[:32],
                source="jungle",
                universe=universe,
                start=start,
                end=end,
                recipe=entry.formula,
                metrics={
                    "effectiveness": round(entry.effectiveness, 5),
                    "rank_ic": round(ic, 5),  # signed — sign is the trade direction
                },
                extra={"n_candidates": n_candidates},
            ),
            root=vault_root,
            overwrite=True,
        )
        ids.append(fid)
    return ids
