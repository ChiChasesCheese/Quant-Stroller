"""Macro catalog ↔ OpenBB FRED second-source reconciliation (qs-c3s).

Canonical = local :class:`~quant.data.macro.store.MacroStore` (or
:func:`~quant.data.macro.ingest.load_macro` cache); corroborator =
:class:`~quant.data.openbb.macro_src.OpenBBMacroSource` (FRED via OpenBB).

**non-PIT**: latest FRED values — revised aggregates (UNRATE) need ALFRED
``vintage=``. Level-based (not returns); universe defaults to
:func:`~quant.data.macro.catalog.fred_backed_ids`.

Hermetic unit path: ``tests/macro/test_macro_reconcile.py`` (injected fetch).

Live (needs OpenBB isolation + FRED key in ``~/.openbb_platform/``)::

    PYTHONPATH=.venv-openbb/lib/python3.12/site-packages:$PYTHONPATH \\
      uv run python research/xsource_openbb_macro_reconcile.py --out /tmp/xval_openbb_macro.json
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import fred_backed_ids
from quant.data.macro.store import MacroStore
from quant.data.openbb.macro_recon import reconcile_catalog_openbb
from quant.data.openbb.macro_src import OpenBBMacroSource


class _StoreCanonical(MacroSource):
    """Read-only MacroStore adapter for reconcile_catalog_openbb."""

    name = "macro_store"

    def __init__(self, store: MacroStore) -> None:
        self._store = store

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        df = self._store.read(series_ids, start=pd.Timestamp(start), end=pd.Timestamp(end))
        if df.empty:
            return empty_series()
        return df[MACRO_COLS]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument(
        "--series",
        nargs="*",
        default=None,
        help="canonical ids (default: all fred_backed_ids)",
    )
    args = ap.parse_args()
    start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    end = datetime.fromisoformat(args.end).replace(tzinfo=UTC) if args.end else datetime.now(tz=UTC)
    series = args.series or fred_backed_ids()
    report = reconcile_catalog_openbb(
        canonical=_StoreCanonical(MacroStore()),
        openbb=OpenBBMacroSource(provider="fred"),
        series_ids=series,
        start=start,
        end=end,
    )
    report["as_of"] = datetime.now(tz=UTC).isoformat(timespec="seconds")
    for p in report["pairs"]:
        print(
            f"  {p['symbol']:8} {p['verdict']:4} level-corr={p['correlation']} "
            f"scale={p['scale_ratio']} n={p['n_overlap']} div={p['n_divergent']}"
        )
    print(
        f"openbb_macro: {report['n_flagged']}/{report['n_pairs']} flagged: "
        f"{report['flagged_symbols']} (pit={report['pit']})"
    )
    if args.out:
        args.out.write_text(json.dumps([report], ensure_ascii=False, indent=1))
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
