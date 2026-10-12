"""qs-2ytu.2 prereq — the CN futures data layer describes and loads its archive as 2016+.

The fornax archive ``cn_futures/`` holds every DCE / SHFE / ZCE contract from **2005-01-04**
(podT, qs-2ytu.6, #733), but the data layer told every reader "2016":

* ``config/data_contracts/xa_cn_futures.yaml`` declared ``coverage.start: '2016-01-01'``;
* ``quant.data.crossasset.cn_futures_panel`` truncated to ``since="2016-01-01"`` by default;
* no per-contract accessor existed, so a term-structure pod had to re-derive the curve from a
  hand-rolled glob (podK, podT) — the one that cost qs-2ytu.2 an admission ("10.5y").

Offline: the archive is faked under a tmp ``FORNAX_DATASET`` (no network, no fornax).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.data.contract import CONTRACTS_DIR, load_contract

ARCHIVE_START = pd.Timestamp("2005-01-04", tz="UTC")


def _write(fp: Path, dates: pd.DatetimeIndex, px: np.ndarray, *, live: np.ndarray) -> None:
    """A jqdata-shaped futures file: padded to the full calendar, NaN outside ``live``."""
    close = np.where(live, px, np.nan)
    df = pd.DataFrame(
        {
            "date": dates.tz_localize(None),
            "open": close,
            "close": close,
            "high": close,
            "low": close,
            "volume": np.where(live, 5_000.0, np.nan),
            "money": np.where(live, 1e9, np.nan),
            "open_interest": np.where(live, 1e5, np.nan),
            "high_limit": close * 1.05,
            "low_limit": close * 0.95,
            "pre_close": close,
        }
    )
    fp.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(fp)


def _fake_archive(root: Path) -> None:
    dates = pd.bdate_range("2005-01-04", "2018-12-31")
    n = len(dates)
    px = 30_000.0 * np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.01, n)))
    every = np.ones(n, dtype=bool)
    fut = root / "cn_futures"
    for code in ("CU8888.XSGE", "CU9999.XSGE"):  # vendor splices: in BOTH dirs (podT)
        _write(fut / "continuous" / f"{code}.parquet", dates, px, live=every)
        _write(fut / "daily" / f"{code}.parquet", dates, px, live=every)
    meta = []
    for code, lo, hi in (
        ("CU0503.XSGE", "2005-01-04", "2005-03-15"),
        ("CU0506.XSGE", "2005-01-04", "2005-06-15"),
        ("ME1105.XZCE", "2010-06-01", "2011-05-13"),
    ):
        live = (dates >= lo) & (dates <= hi)
        _write(fut / "daily" / f"{code}.parquet", dates, px, live=live)
        meta.append({"code": code, "end_date": pd.Timestamp(hi), "exch": code[-4:]})
    (fut / "meta").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(meta).to_parquet(fut / "meta" / "securities.parquet")


def _starts_by(index: pd.Index, when: pd.Timestamp) -> bool:
    """The detector: does a loaded panel reach back to ``when``?"""
    return len(index) > 0 and pd.Timestamp(index.min()) <= when + pd.Timedelta(days=7)


def test_cn_futures_layer_reaches_the_2005_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Was xfail(strict) "qs-2ytu.2: cn_futures data layer declares/loads 2016+ only" (red at
    # 931f934a); fixed in the same PR -> permanent regression guard.
    contract = load_contract(CONTRACTS_DIR / "xa_cn_futures.yaml")
    assert pd.Timestamp(contract.coverage["start"]) <= ARCHIVE_START.tz_localize(None)

    _fake_archive(tmp_path)
    monkeypatch.setenv("FORNAX_DATASET", str(tmp_path))
    from quant.data import crossasset

    panel = crossasset.cn_futures_panel()
    assert _starts_by(panel["close"].index, ARCHIVE_START)

    long = crossasset.cn_futures_contracts()  # per-contract accessor
    assert _starts_by(pd.DatetimeIndex(long["date"]), ARCHIVE_START)
    assert not long["code"].str.contains(r"(?:8888|9999)\.").any()  # never the vendor splice
    assert long["close"].notna().all()  # the NaN calendar padding is dropped
    assert set(long.loc[long["code"] == "ME1105.XZCE", "lineage"]) == {"MA"}  # re-code chained


def test_starts_by_detector_fires_on_a_truncated_panel_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_archive(tmp_path)
    monkeypatch.setenv("FORNAX_DATASET", str(tmp_path))
    from quant.data import crossasset

    truncated = crossasset.cn_futures_panel(since="2016-01-01")
    assert not _starts_by(truncated["close"].index, ARCHIVE_START)  # the defect shape -> fires
    full = pd.read_parquet(tmp_path / "cn_futures" / "continuous" / "CU8888.XSGE.parquet")
    assert _starts_by(pd.DatetimeIndex(full["date"]), ARCHIVE_START.tz_localize(None))
