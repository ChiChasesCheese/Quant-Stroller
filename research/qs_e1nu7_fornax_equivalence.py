"""qs-e1nu.7 — the shipped pods reproduce their pre-rewrite loaders on the REAL fornax archive.

``tests/probes/test_qs_e1nu_7.py`` pins the same equivalences on a synthetic jqdata tree, which is
what keeps working after fornax is gone. It cannot answer one question: does the real archive carry
a shape the fixture does not? 5511 names, 2005-2026, vendor columns that vary per instrument — a
code with ``money`` but no ``factor``, a component file with bare codes, a non-numeric index close.
Each of those would move a delivered verdict and none of them is visible off-host.

So this script holds both ends at once:

* ``legacy_*`` below are the loader bodies **verbatim as they stood on ``main``** (module globals
  turned into parameters, ``print`` diagnostics dropped — nothing else), and
* the other side is the **pod module as shipped on this branch**, imported and called, not a
  re-typing of the accessors. What is compared is therefore the delivered code path against the
  one replacing it, not two paraphrases of the data layer.

It is the generator of ``research/logs/qs_e1nu7_fornax_equivalence.json`` and is committed
alongside that receipt, because a receipt whose producer is not in the repo cannot be re-derived.
Memory discipline is part of the contract (fornax is borrowed): no check holds two full sets of
per-code frames — the frame comparisons stream.

Run on fornax, read-only::

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/qs_e1nu7_fornax_equivalence.py

Exit status is non-zero if any check fails, so a red run cannot be mistaken for a green receipt.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import socket
import subprocess
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow
import pyarrow.parquet as pq
from pandas.testing import assert_frame_equal, assert_series_equal

from quant.data.cn_ashare import (
    cn_index_components,
    cn_iter_price_frames,
    cn_price_frames,
    cn_root,
)
from research.pods.podB_index_recon.index_reconstitution import membership_panel
from research.pods.podJ_call_auction.cn_call_auction import SNAPSHOT_COLS

HERE = Path(__file__).resolve().parent
OUT = HERE / "logs" / "qs_e1nu7_fornax_equivalence.json"


def pod(name: str, relpath: str) -> Any:
    """Import a pod's ``eval.py`` as a module (the pods are scripts, not a package)."""
    spec = importlib.util.spec_from_file_location(f"_qs_e1nu7_{name}", HERE / relpath)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------ legacy loaders, verbatim ----


def legacy_norm_code(code: str) -> str:
    """podD ``_norm_code``."""
    s = str(code)
    if "." in s:
        return s
    return f"{s}.XSHG" if s.startswith("6") else f"{s}.XSHE"


def legacy_pit_universe_single(path: Path) -> pd.DataFrame:
    """podF / podF2 / podI / podJ / podL ``_pit_universe``."""
    comp = pd.read_parquet(path)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def legacy_pit_universe_union(index_dir: Path, indices: tuple[str, ...]) -> pd.DataFrame:
    """podD ``_pit_universe`` — union, including the ``_norm_code`` map podD applied."""
    frames = []
    for name in indices:
        fp = index_dir / f"components_{name}.parquet"
        if not fp.exists():
            continue
        comp = pd.read_parquet(fp, columns=["date", "code"])
        comp["date"] = pd.to_datetime(comp["date"], utc=True)
        comp["code"] = comp["code"].map(legacy_norm_code)
        frames.append(comp)
    if not frames:
        return pd.DataFrame()
    allc = pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])
    wide = (
        allc.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )
    return wide


def legacy_load_components_b(component_files: dict[str, Path], index_dir: Path) -> pd.DataFrame:
    """podB ``_load_components`` — the LONG union frame."""
    frames: list[pd.DataFrame] = []
    for name, fp in component_files.items():  # noqa: B007 - `name` fed the dropped print()
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "code"])
        frames.append(df)
    if not frames:
        raise FileNotFoundError(f"no component files under {index_dir}")
    return pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])


def legacy_price_panels_d(price_dir: Path, codes: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """podD ``_price_panels`` — adjusted close plus the yuan-turnover panel."""
    close_cols: dict[str, pd.Series] = {}
    money_cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        cols = ["date", "close", "factor", "paused"]
        df = pd.read_parquet(fp)
        have_money = "money" in df.columns
        df = df[[c for c in cols + (["money"] if have_money else []) if c in df.columns]]
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        close_cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        if have_money:
            money_cols[code] = pd.Series(df["money"].to_numpy(), index=ts)
    close = pd.DataFrame(close_cols).sort_index()
    money = pd.DataFrame(money_cols).sort_index() if money_cols else pd.DataFrame(index=close.index)
    return close, money


def legacy_price_panels_i(
    price_dir: Path, codes: list[str]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """podI ``_price_panels`` — adjusted close, an ``at_limit`` mask, median turnover."""
    close_cols: dict[str, pd.Series] = {}
    limit_cols: dict[str, pd.Series] = {}
    liq: dict[str, float] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        if not {"date", "close", "factor", "paused"}.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        close_cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        if {"high_limit", "low_limit"}.issubset(df.columns):
            hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
            lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
            raw = pd.to_numeric(df["close"], errors="coerce").to_numpy()
            limit_cols[code] = pd.Series(
                np.isclose(raw, hi, rtol=1e-4) | np.isclose(raw, lo, rtol=1e-4), index=ts
            )
        vol_col = next((c for c in ("money", "amount") if c in df.columns), None)
        if vol_col is not None:
            liq[code] = float(pd.to_numeric(df[vol_col], errors="coerce").median())
        elif "volume" in df.columns:
            liq[code] = float((df["close"] * df["volume"]).median())
    close = pd.DataFrame(close_cols).sort_index()
    at_limit = (
        pd.DataFrame(limit_cols).reindex(index=close.index, columns=close.columns).fillna(False)
        if limit_cols
        else pd.DataFrame(False, index=close.index, columns=close.columns)
    )
    return close, at_limit.astype(bool), pd.Series(liq, dtype=float)


def legacy_load_fornax_i(
    index_dir: Path, price_dir: Path, name: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """podI ``_load_fornax`` — the PIT-masked panels the verdict was computed on."""
    member = legacy_pit_universe_single(index_dir / f"components_{name}.parquet")
    ever = list(member.columns)
    close, at_limit, _liq = legacy_price_panels_i(price_dir, ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    at_limit = at_limit.reindex(index=close.index, columns=close.columns).fillna(False).astype(bool)
    return close, at_limit


def legacy_load_fornax_price_frames_j(
    price_dir: Path, codes: Iterable[str]
) -> dict[str, pd.DataFrame]:
    """podJ ``_load_fornax_price_frames``."""
    frames: dict[str, pd.DataFrame] = {}
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.exists():
            continue
        frames[code] = pd.read_parquet(fp)
    return frames


def legacy_index_close_h(index_daily: Path, code: str) -> pd.Series:
    """podH ``_index_close``."""
    fp = index_daily / f"{code}.parquet"
    if not fp.exists():
        return pd.Series(dtype=float)
    df = pd.read_parquet(fp, columns=["date", "close"])
    ts = pd.to_datetime(df["date"], utc=True)
    return pd.Series(df["close"].to_numpy(dtype=float), index=ts).sort_index()


def legacy_ashare_index_k(ashare_index: Path) -> pd.Series:
    """podK ``_load_ashare_index``."""
    if not ashare_index.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(ashare_index)
    ts = pd.to_datetime(d["date"], utc=True)
    s = pd.Series(pd.to_numeric(d["close"], errors="coerce").to_numpy(), index=ts).sort_index()
    return s.pct_change(fill_method=None)


def legacy_concat_shards(directory: Path, pattern: str) -> pd.DataFrame:
    """podI ``_locked_frame`` / podD ``_fin_sec_panels`` shard walk."""
    fs = sorted(directory.glob(pattern))
    return pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True) if fs else pd.DataFrame()


# ------------------------------------------------------------------------------- the checks -----
CHECKS: list[dict[str, Any]] = []


def record(name: str, equal: bool, **facts: Any) -> None:
    CHECKS.append({"check": name, "equal": bool(equal), **facts})
    print(f"  [{'OK ' if equal else 'FAIL'}] {name}  {facts}", flush=True)


def same(a: Any, b: Any, **kw: Any) -> bool:
    try:
        if isinstance(a, pd.Series):
            assert_series_equal(a, b, check_exact=True, **kw)
        else:
            assert_frame_equal(a, b, check_exact=True, **kw)
    except AssertionError as exc:
        print(f"      MISMATCH: {str(exc)[:900]}", flush=True)
        return False
    return True


def check_components(index_dir: Path, pod_b: Any) -> None:
    """podB's LONG union — the one place de-duplication is a row count, not a folded cell."""
    names = ("hs300", "zz500", "zz1000", "sz50")
    files = {n: index_dir / f"components_{n}.parquet" for n in names}
    old = legacy_load_components_b(files, index_dir)
    new = pod_b._load_components()

    old_utc = old.assign(date=pd.to_datetime(old["date"], utc=True))
    values_equal = same(
        old_utc.sort_values(["date", "code"]).reset_index(drop=True),
        new.sort_values(["date", "code"]).reset_index(drop=True),
    )
    grid = pd.DatetimeIndex(sorted(pd.to_datetime(new["date"], utc=True).unique()))
    panel_equal = same(membership_panel(old, grid), membership_panel(new, grid))
    record(
        "podB_components_union_long",
        len(old) == len(new) and values_equal and panel_equal,
        rows=len(new),
        rows_legacy=len(old),
        rows_before_dedup=int(sum(pq.ParquetFile(fp).metadata.num_rows for fp in files.values())),
        codes=int(new["code"].nunique()),
        membership_panel_shape=list(membership_panel(new, grid).shape),
    )
    unnormalized = [c for c in new["code"].unique() if legacy_norm_code(c) != c]
    record(
        "norm_code_is_identity_on_components",
        not unnormalized,
        n_codes_checked=int(new["code"].nunique()),
        n_unnormalized=len(unnormalized),
        sample=[str(c) for c in unnormalized[:5]],
    )


def check_pit_masks(index_dir: Path, pod_d: Any, pod_i: Any, pod_j: Any) -> pd.DataFrame:
    """podD's union form and the single-file form five pods shared. Returns podD's mask."""
    old_u = legacy_pit_universe_union(index_dir, pod_d.UNIVERSE_INDICES)
    new_u = pod_d._pit_universe(pod_d.UNIVERSE_INDICES)
    record(
        "podD_pit_universe_union",
        same(old_u, new_u),
        indices=list(pod_d.UNIVERSE_INDICES),
        shape=list(new_u.shape),
        span=[str(new_u.index.min()), str(new_u.index.max())],
    )
    for uni in ("zz1000", "hs300"):
        old_m = legacy_pit_universe_single(index_dir / f"components_{uni}.parquet")
        new_m = pod_i._pit_universe(uni)
        record(
            f"podI_pit_universe_{uni}",
            same(old_m, new_m),
            shape=list(new_m.shape),
            span=[str(new_m.index.min()), str(new_m.index.max())],
        )
    old_j = legacy_pit_universe_single(index_dir / "components_zz1000.parquet")
    record("podJ_pit_universe_zz1000", same(old_j, pod_j._pit_universe("zz1000")))
    return new_u


def check_index_level(index_daily: Path, pod_h: Any, pod_k: Any) -> None:
    """The same file read by two different numeric rules; only one survived into the accessor."""
    old_h = legacy_index_close_h(index_daily, "000300.XSHG")
    record("podH_index_close_000300", same(old_h, pod_h._index_close("000300.XSHG")), n=len(old_h))

    raw = pd.read_parquet(index_daily / "000300.XSHG.parquet", columns=["close"])["close"]
    n_non_numeric = int(pd.to_numeric(raw, errors="coerce").isna().sum() - raw.isna().sum())
    old_k = legacy_ashare_index_k(index_daily / "000300.XSHG.parquet")
    record(
        "podK_ashare_index_returns_000300",
        same(old_k, pod_k._load_ashare_index()),
        close_dtype=str(raw.dtype),
        # podK coerced a dirty close to NaN; the accessor (podH's rule) raises. Equal only because
        # this is 0 — if it is ever non-zero the two rules genuinely disagree and the receipt says so.
        n_non_numeric=n_non_numeric,
    )


def check_axes(root: Path, pod_i: Any, pod_j: Any) -> None:
    old_locked = legacy_concat_shards(root / "locked_shares", "locked_*.parquet")
    new_locked = pod_i._locked_frame()
    record(
        "axis_locked_shares",
        same(old_locked, new_locked),
        rows=len(new_locked),
        shards=len(sorted((root / "locked_shares").glob("locked_*.parquet"))),
    )
    del old_locked, new_locked

    # 10.5M rows across eleven shards: compare one shard at a time, never both archives at once.
    paths = sorted((root / "call_auction").glob("call_auction_*.parquet"))
    shard_stream = pod_j._fornax_auction_chunks(None)
    rows, ok, n = 0, True, 0
    for fp, new_shard in zip(paths, shard_stream, strict=False):
        old_shard = pd.read_parquet(fp, columns=list(SNAPSHOT_COLS))
        ok = same(old_shard, new_shard, obj=fp.name) and ok
        rows += len(new_shard)
        n += 1
        del old_shard, new_shard
    record(
        "axis_call_auction_shards",
        ok and n == len(paths),
        shards=n,
        shards_on_disk=len(paths),
        rows=rows,
        columns=list(SNAPSHOT_COLS),
    )


def check_pod_d_panels(price_dir: Path, codes: list[str], pod_d: Any) -> None:
    """The pair whose column rule the accessor rewrote: one pass with a merged ``need`` set.

    The receipt this file replaces was produced when ``cn_adjusted_close`` made two calls, the
    turnover one needing only ``{date, paused, money}``. Today both panels come from a single pass
    needing ``{date, paused, close, factor}``, so a code carrying ``money`` but no ``factor`` would
    have reached the money panel then and reaches neither now. The census below is what makes that
    a measured zero rather than an assumption.
    """
    old_close, old_money = legacy_price_panels_d(price_dir, codes)
    new_close, new_money = pod_d._price_panels(codes)
    have: dict[str, int] = {
        "money_and_factor": 0,
        "money_no_factor": 0,
        "factor_no_money": 0,
        "neither": 0,
    }
    for code in codes:
        fp = price_dir / f"{code}.parquet"
        if not fp.is_file():
            continue
        cols = set(pq.ParquetFile(fp).schema_arrow.names)
        money, factor = "money" in cols, "factor" in cols
        bucket = (
            "money_and_factor"
            if money and factor
            else "money_no_factor"
            if money
            else "factor_no_money"
            if factor
            else "neither"
        )
        have[bucket] += 1
    record(
        "podD_close_and_money",
        same(old_close, new_close) and same(old_money, new_money),
        close_shape=list(new_close.shape),
        money_shape=list(new_money.shape),
        column_census=have,
    )


def check_pod_i(index_dir: Path, price_dir: Path, pod_i: Any) -> None:
    for uni in ("zz1000", "hs300"):
        old_close, old_limit = legacy_load_fornax_i(index_dir, price_dir, uni)
        new_close, new_limit = pod_i._load_fornax(uni)
        record(
            f"podI_load_fornax_{uni}",
            same(old_close, new_close) and same(old_limit, new_limit),
            close_shape=list(new_close.shape),
            span=[str(new_close.index.min().date()), str(new_close.index.max().date())],
            n_nan_cells=int(new_close.isna().to_numpy().sum()),
            at_limit_true=int(new_limit.to_numpy().sum()),
        )
        del old_close, old_limit, new_close, new_limit


def check_pod_j(price_dir: Path, pod_j: Any) -> None:
    """podJ's frames and its seven panels.

    The frame comparison streams (one new frame live at a time against the legacy dict) so this
    never holds two ~1GB frame sets; the panels are then built from the frame set proved equal,
    which composes to the same claim at half the memory.
    """
    ever = list(pod_j._pit_universe("zz1000").columns)
    legacy_frames = legacy_load_fornax_price_frames_j(price_dir, ever)

    order: list[str] = []
    bad: list[str] = []
    for code, frame in cn_iter_price_frames(ever):
        order.append(code)
        if code not in legacy_frames or not same(frame, legacy_frames[code], obj=code):
            bad.append(code)
    frames_equal = not bad and order == list(legacy_frames)
    record(
        "podJ_price_frames_zz1000",
        frames_equal,
        n_frames=len(order),
        n_legacy=len(legacy_frames),
        n_mismatched=len(bad),
    )

    old_panels = legacy_price_panels_j_from(legacy_frames)
    new_panels = pod_j._price_panels(legacy_frames)
    panels_equal = set(old_panels) == set(new_panels) and all(
        same(old_panels[k], new_panels[k], obj=k) for k in old_panels
    )
    record(
        "podJ_price_panels_zz1000",
        panels_equal,
        panels=sorted(new_panels),
        shape=list(new_panels["close_adj"].shape),
        span=[
            str(new_panels["close_adj"].index.min().date()),
            str(new_panels["close_adj"].index.max().date()),
        ],
        n_nan_cells=int(new_panels["close_adj"].isna().to_numpy().sum()),
    )


_PRICE_FIELDS_J = ("open", "close", "factor", "high_limit", "low_limit")


def legacy_price_panels_j_from(frames: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """podJ ``_price_panels``."""
    cols: dict[str, dict[str, pd.Series]] = {
        k: {} for k in ("open_adj", "close_adj", *_PRICE_FIELDS_J)
    }
    for code, df in frames.items():
        if not {"date", "paused", *_PRICE_FIELDS_J}.issubset(df.columns):
            continue
        d = df[df["paused"] == 0.0]
        if d.empty:
            continue
        ts = pd.to_datetime(d["date"], utc=True)
        factor = d["factor"].astype(float).to_numpy()
        cols["open_adj"][code] = pd.Series(d["open"].astype(float).to_numpy() * factor, index=ts)
        cols["close_adj"][code] = pd.Series(d["close"].astype(float).to_numpy() * factor, index=ts)
        for field in _PRICE_FIELDS_J:
            cols[field][code] = pd.Series(d[field].astype(float).to_numpy(), index=ts)
    return {k: pd.DataFrame(v).sort_index() for k, v in cols.items()}


# The files whose behaviour this receipt certifies. Their content hashes go into the receipt so a
# reviewer can check that the code which produced it is the code in the tree — a self-reported
# commit SHA cannot be checked, and this receipt exists precisely because the last one could not be.
CERTIFIED_SOURCES = (
    "src/quant/data/cn_ashare.py",
    "research/qs_e1nu7_fornax_equivalence.py",
    "research/pods/podB_index_recon/eval.py",
    "research/pods/podD_margin_flow/eval.py",
    "research/pods/podH_cn_option_varharvest/eval.py",
    "research/pods/podI_lockup_supply/eval.py",
    "research/pods/podJ_call_auction/eval.py",
    "research/pods/podK_futures_member/eval.py",
)


def provenance(root: Path) -> dict[str, Any]:
    """Facts a reviewer can check, and none that they cannot.

    ``git`` is trusted only when the repository it finds is the one this file lives in. Deployed as
    a plain directory on fornax there is no ``.git`` here, and ``git`` happily walks up to whatever
    unrelated repository owns the parent — the first run of this script recorded ``commit:
    bb0e2b80 "ignore nested framework repo quant/"``, a commit from a different project. A receipt
    that names the wrong commit is worse than one that names none, so when the toplevel does not
    match we fall back to ``QS_E1NU7_COMMIT`` and say so in ``commit_source``. The content hashes
    below are the field that actually binds this receipt to code: they need no trust at all.
    """
    repo = HERE.parent

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=False, cwd=repo
        ).stdout.strip()

    owned = Path(git("rev-parse", "--show-toplevel") or "/nonexistent").resolve() == repo.resolve()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "generated_by": "research/qs_e1nu7_fornax_equivalence.py",
        "commit": git("rev-parse", "HEAD") if owned else os.environ.get("QS_E1NU7_COMMIT", ""),
        "commit_source": "git" if owned else "QS_E1NU7_COMMIT env (deployed without .git)",
        "commit_subject": git("log", "-1", "--format=%s") if owned else "",
        "worktree_dirty": bool(git("status", "--porcelain")) if owned else None,
        "source_sha256": {
            rel: hashlib.sha256((repo / rel).read_bytes()).hexdigest()
            for rel in CERTIFIED_SOURCES
            if (repo / rel).is_file()
        },
        "host": socket.gethostname(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "pyarrow": pyarrow.__version__,
        "archive_root": str(root),
    }


def main() -> int:
    root = cn_root()
    index_dir, price_dir = root / "index", root / "daily" / "price"
    index_daily = root / "index_daily"
    print(f"archive: {root}", flush=True)
    if not price_dir.is_dir():
        print("no jqdata price zone on this host — this script is fornax-only.", flush=True)
        return 2

    pod_b = pod("podB", "pods/podB_index_recon/eval.py")
    pod_d = pod("podD", "pods/podD_margin_flow/eval.py")
    pod_h = pod("podH", "pods/podH_cn_option_varharvest/eval.py")
    pod_i = pod("podI", "pods/podI_lockup_supply/eval.py")
    pod_j = pod("podJ", "pods/podJ_call_auction/eval.py")
    pod_k = pod("podK", "pods/podK_futures_member/eval.py")

    check_components(index_dir, pod_b)
    mask_d = check_pit_masks(index_dir, pod_d, pod_i, pod_j)
    check_index_level(index_daily, pod_h, pod_k)
    check_axes(root, pod_i, pod_j)
    check_pod_d_panels(price_dir, list(mask_d.columns), pod_d)
    del mask_d
    check_pod_i(index_dir, price_dir, pod_i)
    check_pod_j(price_dir, pod_j)

    # a spot check that the eager accessor and its streaming form agree on the real archive too
    sample = [str(c) for c in cn_index_components("hs300")["code"].unique()[:200]]
    eager = cn_price_frames(sample)
    streamed = [c for c, f in cn_iter_price_frames(sample) if same(f, eager[c], obj=c)]
    record("iter_price_frames_matches_eager", streamed == list(eager), n_codes=len(streamed))

    all_equal = all(c["equal"] for c in CHECKS)
    payload = {"all_equal": all_equal, "provenance": provenance(root), "checks": CHECKS}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n{'ALL EQUAL' if all_equal else 'MISMATCH'} -> {OUT}", flush=True)
    return 0 if all_equal else 1


if __name__ == "__main__":
    raise SystemExit(main())
