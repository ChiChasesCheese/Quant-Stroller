"""Multi-root warehouse inventory scanner — the feeder for `quant warehouse-report`.

The data warehouse spans several physical roots, not just the EODHD lake: CN jqdata lives in
``~/dataset/cn_stock``, cross-asset (global equity / futures / options / commodities / crypto /
fx) in ``~/dataset``, EDGAR / FINRA / CFTC under ``~/workspace/zc/data_lake/raw``. A reachability
report that scans only ``raw/eodhd`` marks every CN/cross-asset contract as un-materialized even
though the data is on disk (just under a different root) — which is exactly the "all ❌" bug.

This scanner resolves EACH data contract to its actual on-disk location (by ``source`` → root)
and scans it, emitting the rich ``{axes: {<contract-id>: {files, mb, last_fetched}}}`` inventory
that ``warehouse_report`` id-matches exactly. Standalone (stdlib + PyYAML) so it runs on fornax
against the real roots.

Run on fornax::

    python scripts/warehouse_inventory.py --contracts config/data_contracts \
        --out ~/workspace/zc/wh_inventory.json
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

# source → filesystem root the contract's `path` is relative to. None = not a file-backed
# source on fornax (e.g. openbb facade / live API) → left un-materialized honestly.
SOURCE_ROOTS: dict[str, str] = {
    "eodhd": "~/workspace/zc/data_lake/raw/eodhd",
    # xch's EODHD mirror on the shared fornax box. Read-only for us and NOT our source of
    # truth (that stays `eodhd` above) — but it is wider and fresher on several axes, so the
    # contracts pointing here are scanned like any other rather than silently un-materialized.
    "eodhd_shared": "~/dataset/eodhd",
    "jqdata": "~/dataset/cn_stock",
    "akshare": "~/dataset/cn_stock",
    "crossasset": "~/dataset",
    "edgar": "~/workspace/zc/data_lake",
    "finra": "~/workspace/zc/data_lake",
    "cftc_socrata": "~/workspace/zc/data_lake",
    "sec": "~/workspace/zc/quant/data",  # insider Form4 (committed repo baseline)
    "alfred": "~/workspace/zc/quant",  # macro vintages (committed MacroStore market_data/macro)
    # lake-archived vendors whose contract paths read raw/<vendor>/... (qs-bx2k)
    "histdata": "~/workspace/zc/data_lake",
    "ibkr": "~/workspace/zc/data_lake",
    "deribit": "~/workspace/zc/data_lake",
    "fred": "~/workspace/zc/data_lake",
    "ken_french": "~/workspace/zc/data_lake",
    "shiller": "~/workspace/zc/data_lake",
    # committed repo files (market_data/...) and the gitignored baseline cache
    "repo": "~/workspace/zc/quant",
    "macro_catalog": "~/workspace/zc/quant",
    "baseline": "~/workspace/zc/quant",
}

# per-contract root overrides where source→root is too coarse (data lives off its source's
# default root — e.g. northbound is akshare-sourced but archived under the eodhd data_lake).
CONTRACT_ROOT_OVERRIDES: dict[str, str] = {
    "cn.northbound_hold": "~/workspace/zc/data_lake/raw",
    "cn.northbound_flow": "~/workspace/zc/data_lake/raw",
}


def _scan_subpath(path_template: str) -> str:
    """The directory prefix of a contract `path`, up to the first ``{template}`` segment.

    ``financials/{statement}.parquet`` → ``financials``;
    ``daily/price/{code}.parquet`` → ``daily/price``;
    ``crypto_data/adjusted_close.npz`` → ``crypto_data`` (single file → its parent dir);
    ``raw/edgar/fsds/{yyyy}q{q}.zip`` → ``raw/edgar/fsds``; ``eod/{ex}/{code}.parquet`` → ``eod``.
    """
    keep: list[str] = []
    for seg in path_template.strip("/").split("/"):
        if "{" in seg:  # a templated dir/filename segment → its parent is the scan dir
            break
        keep.append(seg)
    if keep and "." in keep[-1]:  # a concrete filename (no template) → scan its parent
        keep = keep[:-1]
    return "/".join(keep)


def _scan_axis(root: Path, subpath: str) -> dict[str, Any] | None:
    target = root / subpath if subpath else root
    if not target.is_dir():
        return None
    files = [f for f in target.rglob("*") if f.is_file()]
    if not files:
        return None
    mtimes = [f.stat().st_mtime for f in files]
    last = datetime.fromtimestamp(max(mtimes), tz=UTC).date().isoformat()
    return {
        "files": len(files),
        "mb": round(sum(f.stat().st_size for f in files) / 1e6, 1),
        "last_fetched": last,
    }


def build_inventory(contracts_dir: Path) -> dict[str, Any]:
    axes: dict[str, Any] = {}
    for yml in sorted(contracts_dir.glob("*.yaml")):
        if yml.name.startswith("_"):
            continue
        try:
            c = yaml.safe_load(yml.read_text())
        except Exception:
            continue
        cid, source, path = c.get("id"), c.get("source"), c.get("path")
        if not (cid and source and path):
            continue
        root_spec = CONTRACT_ROOT_OVERRIDES.get(str(cid)) or SOURCE_ROOTS.get(str(source))
        if root_spec is None:
            continue  # live/facade source, not file-backed → honestly un-materialized
        root = Path(root_spec).expanduser()
        single = root / str(path)
        if "{" not in str(path) and single.is_file():
            # a concrete single-file dataset (fund_portfolio.parquet, prices.parquet, ...): stat
            # that file, not its parent dir — the parent may be a whole vendor root
            st = single.stat()
            axis: dict[str, Any] | None = {
                "files": 1,
                "mb": round(st.st_size / 1e6, 1),
                "last_fetched": datetime.fromtimestamp(st.st_mtime, tz=UTC).date().isoformat(),
            }
        else:
            axis = _scan_axis(root, _scan_subpath(str(path)))
        if axis is not None:
            axes[str(cid)] = axis
    host = os.uname().nodename if hasattr(os, "uname") else None
    return {
        "as_of": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "host": host,
        "axes": axes,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--contracts", type=Path, default=Path("config/data_contracts"))
    ap.add_argument("--out", type=Path, default=None, help="write JSON here (else stdout)")
    args = ap.parse_args()
    inv = build_inventory(args.contracts)
    text = json.dumps(inv, ensure_ascii=False, indent=1)
    if args.out:
        args.out.write_text(text)
        print(f"wrote {args.out} — {len(inv['axes'])} materialized axes")
    else:
        print(text)


if __name__ == "__main__":
    main()
