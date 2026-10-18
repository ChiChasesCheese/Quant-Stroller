"""Reality-vs-contract scan — run ON fornax where the data lives.

For every contract in ``config/data_contracts/`` this samples a real file from the
dataset's on-disk path, validates it against the contract's own declaration
(:func:`quant.data.contract.validate_contract`), and writes a machine- and
human-readable status snapshot to ``research/data_status.md`` (+ ``.json``).

The CLI ``quant data-contracts`` shows the *declarations* (always available,
offline). This script adds the *health status* (needs the data, hence fornax).
Together they are the one thing an agent reads to know both a dataset's
preassumptions and whether reality still matches them.

Run:  CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \
      ~/miniconda3/envs/zc/bin/python scripts/data_contract_scan.py
"""

from __future__ import annotations

import glob
import json
import os
import re
from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from quant.data.contract import Contract, ContractVerdict, load_catalog, validate_contract

# source -> on-disk root (fornax). Override via env for other hosts. A contract's `path` is
# relative to its source's root; lake-archived vendors (edgar/finra/histdata/ib/...) carry a
# `raw/<vendor>/...` path relative to the data_lake root. Keep in step with
# scripts/warehouse_inventory.py SOURCE_ROOTS.
_LAKE = os.path.expanduser(os.environ.get("QUANT_LAKE", "~/workspace/zc/data_lake"))
_REPO = str(Path(__file__).resolve().parents[1])
ROOTS = {
    "jqdata": os.environ.get("CN_DATASET", os.path.expanduser("~/dataset/cn_stock")),
    "eodhd": os.path.join(_LAKE, "raw", "eodhd"),
    "eodhd_shared": os.path.expanduser("~/dataset/eodhd"),  # xch's mirror, read-only
    "akshare": os.path.join(_LAKE, "raw"),
    "crossasset": os.path.expanduser("~/dataset"),
    **dict.fromkeys(
        (
            "edgar",
            "finra",
            "cftc_socrata",
            "histdata",
            "ibkr",
            "deribit",
            "fred",
            "ken_french",
            "shiller",
        ),
        _LAKE,
    ),
    "sec": os.path.join(_REPO, "data"),  # insider Form 4 (gitignored repo data/)
    **dict.fromkeys(("repo", "alfred", "macro_catalog", "baseline"), _REPO),
}

# a sample larger than this is read one row group at a time (us.eod_clean_shared is a single
# 1.7 GB / 49M-row parquet — a full read would page a borrowed box for one schema check)
_MAX_FULL_READ_BYTES = 256 * 1024 * 1024
_TOKEN = re.compile(r"\{[^}]+\}")

GLYPH = {"ok": "✓", "warn": "⚠", "fail": "✗"}


def _sample(contract: Contract) -> tuple[pd.DataFrame | None, bool]:
    """Read one real file for this contract. Returns (df, multi_file).

    ``df`` is None for npz/json datasets (not row-sampled). ``multi_file`` is True
    when the path matched more than one parquet — the single sample then can't
    speak to the whole dataset's start date, so the caller skips coverage_start.
    """
    root = ROOTS.get(contract.source)
    if root is None:
        return None, False
    glob_pat = _TOKEN.sub("*", contract.path)  # every {token} is a wildcard
    matches = sorted(glob.glob(os.path.join(root, glob_pat), recursive=True))
    if not matches:
        # try a recursive fallback for nested layouts
        matches = sorted(
            glob.glob(os.path.join(root, "**", os.path.basename(glob_pat)), recursive=True)
        )
    parquet = [m for m in matches if m.endswith(".parquet")]
    if not parquet:
        return None, False
    # newest match: for year-partitioned datasets this is the freshest partition,
    # so a freshness check reflects the dataset, not its oldest file.
    # Walk back past empty files (us.corporate_actions legitimately holds many zero-row
    # parquets — an empty sample would read as "missing every declared column").
    multi = len(parquet) > 1
    df: pd.DataFrame | None = None
    for path in reversed(parquet[-20:]):
        try:
            if os.path.getsize(path) > _MAX_FULL_READ_BYTES:
                pf = pq.ParquetFile(path)
                df, multi = pf.read_row_group(pf.num_row_groups - 1).to_pandas(), True
            else:
                df = pd.read_parquet(path)
        except Exception:
            return None, False
        if len(df):
            break
    return df, multi


def scan(asof: str) -> list[tuple[str, ContractVerdict | None, str]]:
    catalog = load_catalog()
    rows: list[tuple[str, ContractVerdict | None, str]] = []
    for cid, c in sorted(catalog.items()):
        df, multi = _sample(c)
        if df is None:
            rows.append((cid, None, "declared-only (npz/json or path not found on this host)"))
            continue
        v = validate_contract(c, df, asof=asof, check_coverage_start=not multi)
        first = next((ck.message for ck in v.checks if ck.severity.value != "ok"), "all checks OK")
        rows.append((cid, v, first))
    return rows


def render_md(rows: list[tuple[str, ContractVerdict | None, str]], asof: str) -> str:
    lines = [
        "# Data status — reality vs contract",
        "",
        f"Generated by `scripts/data_contract_scan.py` on fornax, asof **{asof}**.",
        "Declarations live in `config/data_contracts/`; this is the health half.",
        "",
        "| dataset | verdict | rows | actual span | first issue |",
        "| --- | --- | --- | --- | --- |",
    ]
    for cid, v, note in rows:
        if v is None:
            lines.append(f"| `{cid}` | — | — | — | {note} |")
        else:
            span = f"{v.actual_start or '?'} → {v.actual_end or '?'}"
            lines.append(
                f"| `{cid}` | {GLYPH[v.verdict.value]} {v.verdict.value.upper()} "
                f"| {v.n_rows} | {span} | {note} |"
            )
    sampled = [v for _, v, _ in rows if v is not None]
    n_fail = sum(1 for v in sampled if v.verdict.value == "fail")
    n_warn = sum(1 for v in sampled if v.verdict.value == "warn")
    lines += [
        "",
        f"**{len(sampled)}/{len(rows)} sampled** · "
        f"{len(sampled) - n_fail - n_warn} OK · {n_warn} WARN · {n_fail} FAIL "
        f"· {len(rows) - len(sampled)} declared-only.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    asof = date.today().isoformat()
    rows = scan(asof)
    repo = Path(__file__).resolve().parents[1]
    md = repo / "research" / "data_status.md"
    md.write_text(render_md(rows, asof), encoding="utf-8")
    js = repo / "research" / "data_status.json"
    js.write_text(
        json.dumps(
            {
                "asof": asof,
                "rows": [
                    {
                        "id": cid,
                        "note": note,
                        **(v.to_dict() if v is not None else {"verdict": None}),
                    }
                    for cid, v, note in rows
                ],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(render_md(rows, asof))
    print(f"wrote {md} and {js}")


if __name__ == "__main__":
    main()
