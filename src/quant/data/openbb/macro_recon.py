"""Catalog ↔ OpenBB FRED second-source reconciliation (non-PIT).

Uses :func:`quant.data.macro.catalog.fred_backed_ids` as the default universe and
:class:`~quant.data.openbb.macro_src.OpenBBMacroSource` as the corroborator.
Revised aggregates (UNRATE/GDP) must still go through ALFRED vintages for PIT —
this path only checks that latest OpenBB/FRED levels agree with the canonical
macro store / source on shape and scale.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from quant.data.macro.base import MacroSource
from quant.data.macro.catalog import fred_backed_ids
from quant.data.macro.reconcile import levels_from_macro, reconcile_macro_levels


def reconcile_catalog_openbb(
    *,
    canonical: MacroSource,
    openbb: MacroSource,
    start: datetime,
    end: datetime,
    series_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Reconcile catalog fred-backed series: ``canonical`` vs OpenBB FRED.

    Empty / failed fetches are skipped (not fatal). ``pit`` is always ``False``.
    """
    ids = list(series_ids) if series_ids is not None else fred_backed_ids()
    pairs: list[dict[str, Any]] = []
    for sid in ids:
        try:
            a_df = canonical.fetch([sid], start, end)
        except Exception:
            continue
        try:
            b_df = openbb.fetch([sid], start, end)
        except Exception:
            continue
        a = levels_from_macro(a_df, sid)
        b = levels_from_macro(b_df, sid)
        if a.empty or b.empty:
            continue
        pairs.append(
            reconcile_macro_levels(
                sid,
                a,
                b,
                corroborator_name=getattr(openbb, "name", "openbb_macro"),
            )
        )
    flagged = sorted(p["symbol"] for p in pairs if p["verdict"] == "fail")
    return {
        "domain": "macro",
        "canonical": getattr(canonical, "name", "canonical"),
        "corroborators": [getattr(openbb, "name", "openbb_macro")],
        "n_pairs": len(pairs),
        "n_flagged": len(flagged),
        "flagged_symbols": flagged,
        "canonical_suspects": [],
        "pairs": pairs,
        "pit": False,
        "note": (
            "level-based OpenBB FRED second source; non-PIT — "
            "use ALFRED vintage for revised aggregates"
        ),
    }
