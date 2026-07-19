# Fundamentals Data Layer v1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a point-in-time fundamentals data mode (SEC EDGAR) so a value/quality factor can run through `run_experiment` without lookahead.

**Architecture:** A new `quant.data.fundamentals` typed family (source → store → PIT alignment → quality) parallel to the existing bar family, plus a source registry and a `bundle` generalization of the experiment harness so signals see PIT-aligned fundamental panels alongside price. v1 reads SEC `companyfacts` JSON directly (PIT-transparent, fixture-testable); edgartools can swap behind `FundamentalSource` later.

**Tech Stack:** Python 3.11, pandas≥2, numpy<2, requests, duckdb, pytest, ruff, mypy strict.

## Global Constraints

- Python 3.11+; PEP 604 unions; `datetime.UTC`; all timestamps tz-aware UTC.
- `uv run ruff check .` / `uv run ruff format .` clean on new files; `uv run mypy src` adds zero new errors (pre-existing alpaca/grid/config errors are not ours).
- pandas ≥ 2.x; numpy < 2.0. Tests never hit the network.
- Reuse `Severity` and `GateResult` from `quant.data.quality` / `quant.experiment.gates` — do not redefine.
- **PIT integrity is a hard invariant:** a fundamental value must never be visible before its `filed_date`.
- Canonical fundamental record columns (fixed, used across all tasks):
  `["ticker", "cik", "concept", "period_end", "filed_date", "value", "form", "unit"]`.
- Bulk data stays gitignored; only manifests/ledger go to git.

---

### Task 1: Fundamental record schema + `FundamentalSource` ABC

**Files:**
- Create: `src/quant/data/fundamentals/__init__.py` (empty)
- Create: `src/quant/data/fundamentals/base.py`
- Test: `tests/data/test_fundamentals_base.py`

**Interfaces:**
- Produces:
  - `RECORD_COLS: list[str]` = the canonical columns above.
  - `empty_records() -> pd.DataFrame` with those columns.
  - `class FundamentalSource(ABC)` with `name: str` and abstract `fetch(self, tickers: list[str], concepts: list[str], start: datetime | None = None, end: datetime | None = None) -> pd.DataFrame`.

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_fundamentals_base.py
from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS, FundamentalSource, empty_records


def test_record_cols_and_empty() -> None:
    assert RECORD_COLS == [
        "ticker", "cik", "concept", "period_end", "filed_date", "value", "form", "unit"
    ]
    df = empty_records()
    assert list(df.columns) == RECORD_COLS
    assert df.empty


def test_source_is_abstract() -> None:
    assert hasattr(FundamentalSource, "fetch")
    assert getattr(FundamentalSource.fetch, "__isabstractmethod__", False)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_fundamentals_base.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.fundamentals'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/fundamentals/__init__.py
```

```python
# src/quant/data/fundamentals/base.py
"""Fundamentals typed family: point-in-time financial data keyed by filing date.

Unlike bars (regular OHLCV time series), a fundamental record is keyed by
(ticker, concept, period_end, filed_date) — the same fiscal period can be reported
multiple times (as-reported versions), each tagged with the filing date that made
it public. The filed_date is the point-in-time anchor: a value is never knowable
before it was filed."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

RECORD_COLS = ["ticker", "cik", "concept", "period_end", "filed_date", "value", "form", "unit"]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


class FundamentalSource(ABC):
    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """Long-format records (columns = RECORD_COLS), one row per filed value."""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_fundamentals_base.py -q && uv run ruff check src/quant/data/fundamentals tests/data/test_fundamentals_base.py && uv run mypy src/quant/data/fundamentals`
Expected: 2 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/fundamentals/__init__.py src/quant/data/fundamentals/base.py tests/data/test_fundamentals_base.py
git commit -m "feat(fundamentals): record schema + FundamentalSource ABC"
```

---

### Task 2: EDGAR source (companyfacts JSON → records)

**Files:**
- Create: `src/quant/data/fundamentals/edgar.py`
- Test: `tests/data/test_fundamentals_edgar.py`

**Interfaces:**
- Consumes: `RECORD_COLS`, `empty_records`, `FundamentalSource`.
- Produces:
  - `parse_companyfacts(payload: dict, ticker: str, cik: str, concepts: list[str]) -> pd.DataFrame` — pure, no network.
  - `class EdgarFundamentalSource(FundamentalSource)` with `name = "edgar"`, `__init__(self, cik_map: dict[str, str] | None = None, user_agent: str = "quant-research chizhang2048@gmail.com", timeout: float = 15.0)`, and `fetch(...)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_fundamentals_edgar.py
from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from quant.data.fundamentals.edgar import EdgarFundamentalSource, parse_companyfacts

# Minimal companyfacts shape: same period reported by a 10-Q and later a 10-K.
_PAYLOAD = {
    "facts": {
        "us-gaap": {
            "Assets": {
                "units": {
                    "USD": [
                        {"end": "2023-12-31", "val": 100, "filed": "2024-02-01", "form": "10-K"},
                        {"end": "2024-03-31", "val": 110, "filed": "2024-05-01", "form": "10-Q"},
                    ]
                }
            },
            "Liabilities": {"units": {"USD": [
                {"end": "2023-12-31", "val": 40, "filed": "2024-02-01", "form": "10-K"},
            ]}},
        }
    }
}


def test_parse_preserves_filed_dates_and_schema() -> None:
    df = parse_companyfacts(_PAYLOAD, "AAA", "0000000001", ["Assets"])
    assert list(df.columns) == [
        "ticker", "cik", "concept", "period_end", "filed_date", "value", "form", "unit"
    ]
    assert len(df) == 2  # both as-reported versions kept
    assert set(df["filed_date"].astype(str).str[:10]) == {"2024-02-01", "2024-05-01"}
    assert df["filed_date"].dt.tz is not None
    assert df["value"].tolist() == [100.0, 110.0]


def test_parse_only_requested_concepts() -> None:
    df = parse_companyfacts(_PAYLOAD, "AAA", "0000000001", ["Assets"])
    assert set(df["concept"]) == {"Assets"}  # Liabilities not requested


def test_fetch_maps_ticker_to_cik_and_concats() -> None:
    src = EdgarFundamentalSource(cik_map={"AAA": "0000000001"})
    with patch.object(src, "_fetch_companyfacts", return_value=_PAYLOAD):
        df = src.fetch(["AAA"], ["Assets"])
    assert len(df) == 2
    assert set(df["ticker"]) == {"AAA"}


def test_fetch_skips_unknown_ticker() -> None:
    src = EdgarFundamentalSource(cik_map={})
    df = src.fetch(["NOPE"], ["Assets"])
    assert df.empty
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_fundamentals_edgar.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.fundamentals.edgar'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/fundamentals/edgar.py
"""SEC EDGAR fundamentals via the free companyfacts JSON API (point-in-time).

v1 hits `data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json` directly: each fact
carries `filed` (the PIT anchor) and `form`. The same period appears once per
filing (as-reported versions), all preserved. NOTE: never collapse to a single
"latest" value here — that would be a restatement and reintroduce lookahead;
point-in-time selection happens in `pit.as_of_panel`."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import pandas as pd
import requests  # type: ignore[import-untyped]

from quant.data.fundamentals.base import RECORD_COLS, FundamentalSource, empty_records

_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def parse_companyfacts(
    payload: dict[str, Any], ticker: str, cik: str, concepts: list[str]
) -> pd.DataFrame:
    facts = (payload.get("facts") or {}).get("us-gaap") or {}
    rows: list[dict[str, Any]] = []
    for concept in concepts:
        node = facts.get(concept)
        if not node:
            continue
        for unit, items in node.get("units", {}).items():
            for it in items:
                if not all(k in it for k in ("end", "filed", "val")):
                    continue
                rows.append(
                    {
                        "ticker": ticker,
                        "cik": cik,
                        "concept": concept,
                        "period_end": pd.Timestamp(it["end"], tz="UTC"),
                        "filed_date": pd.Timestamp(it["filed"], tz="UTC"),
                        "value": float(it["val"]),
                        "form": it.get("form", ""),
                        "unit": unit,
                    }
                )
    if not rows:
        return empty_records()
    return pd.DataFrame(rows, columns=RECORD_COLS)


class EdgarFundamentalSource(FundamentalSource):
    name = "edgar"

    def __init__(
        self,
        cik_map: dict[str, str] | None = None,
        user_agent: str = "quant-research chizhang2048@gmail.com",
        timeout: float = 15.0,
    ) -> None:
        self._cik_map = cik_map
        self.user_agent = user_agent
        self.timeout = timeout

    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            cik = self._cik_for(ticker)
            if cik is None:
                continue
            payload = self._fetch_companyfacts(cik)
            frames.append(parse_companyfacts(payload, ticker, cik, concepts))
            time.sleep(0.12)  # EDGAR ~10 req/s politeness
        if not frames:
            return empty_records()
        out = pd.concat(frames, ignore_index=True)
        if start is not None:
            out = out[out["filed_date"] >= pd.Timestamp(start)]
        if end is not None:
            out = out[out["filed_date"] <= pd.Timestamp(end)]
        return out.reset_index(drop=True)

    def _cik_for(self, ticker: str) -> str | None:
        if self._cik_map is None:
            self._cik_map = self._load_cik_map()
        return self._cik_map.get(ticker.upper())

    def _fetch_companyfacts(self, cik: str) -> dict[str, Any]:
        resp = requests.get(
            _FACTS_URL.format(cik=cik), headers={"User-Agent": self.user_agent}, timeout=self.timeout
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    def _load_cik_map(self) -> dict[str, str]:
        resp = requests.get(_TICKERS_URL, headers={"User-Agent": self.user_agent}, timeout=self.timeout)
        resp.raise_for_status()
        return {
            row["ticker"].upper(): f"{int(row['cik_str']):010d}" for row in resp.json().values()
        }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_fundamentals_edgar.py -q && uv run ruff check src/quant/data/fundamentals/edgar.py tests/data/test_fundamentals_edgar.py && uv run mypy src/quant/data/fundamentals/edgar.py`
Expected: 4 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/fundamentals/edgar.py tests/data/test_fundamentals_edgar.py
git commit -m "feat(fundamentals): EDGAR companyfacts source (per-filing, PIT-preserving)"
```

---

### Task 3: `FundamentalStore` (long-format incremental storage)

**Files:**
- Create: `src/quant/data/fundamentals/store.py`
- Test: `tests/data/test_fundamentals_store.py`

**Interfaces:**
- Consumes: `RECORD_COLS`, `empty_records`.
- Produces: `class FundamentalStore` with `__init__(self, root: Path | str | None = None)`, `write(self, records: pd.DataFrame) -> int`, `read(self, tickers=None, concepts=None) -> pd.DataFrame`, `latest_filed(self) -> datetime | None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_fundamentals_store.py
from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.store import FundamentalStore


def _rec(ticker, concept, end, filed, val) -> dict:  # type: ignore[no-untyped-def]
    return {
        "ticker": ticker, "cik": "0000000001", "concept": concept,
        "period_end": pd.Timestamp(end, tz="UTC"), "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val), "form": "10-Q", "unit": "USD",
    }


def test_write_read_roundtrip_and_dedup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    df = pd.DataFrame([_rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110)])
    assert store.write(df) == 1
    store.write(df)  # idempotent on (ticker, concept, period_end, filed_date)
    out = store.read()
    assert len(out) == 1
    assert out["value"].iloc[0] == 110.0


def test_read_filters_and_latest_filed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    store.write(pd.DataFrame([
        _rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110),
        _rec("BBB", "Assets", "2024-03-31", "2024-06-01", 200),
    ]))
    assert set(store.read(tickers=["AAA"])["ticker"]) == {"AAA"}
    assert str(store.latest_filed())[:10] == "2024-06-01"


def test_empty_store(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    assert store.read().empty
    assert store.latest_filed() is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_fundamentals_store.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.fundamentals.store'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/fundamentals/store.py
"""Append-only long-format fundamentals store (one parquet file), deduped on the
natural key (ticker, concept, period_end, filed_date) so re-ingesting filings is
idempotent. Incremental: latest_filed() lets callers fetch only newer filings."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.fundamentals.base import RECORD_COLS, empty_records

_KEY = ["ticker", "concept", "period_end", "filed_date"]


class FundamentalStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "fundamentals"
        self.root.mkdir(parents=True, exist_ok=True)
        self._path = self.root / "facts.parquet"

    def write(self, records: pd.DataFrame) -> int:
        if records.empty:
            return 0
        incoming = records[RECORD_COLS].copy()
        if self._path.exists():
            combined = (
                pd.concat([pd.read_parquet(self._path), incoming])
                .drop_duplicates(subset=_KEY, keep="last")
                .reset_index(drop=True)
            )
        else:
            combined = incoming.reset_index(drop=True)
        combined.to_parquet(self._path, index=False)
        return len(incoming)

    def read(
        self, tickers: list[str] | None = None, concepts: list[str] | None = None
    ) -> pd.DataFrame:
        if not self._path.exists():
            return empty_records()
        df = pd.read_parquet(self._path)
        if tickers is not None:
            df = df[df["ticker"].isin(tickers)]
        if concepts is not None:
            df = df[df["concept"].isin(concepts)]
        return df.reset_index(drop=True)

    def latest_filed(self) -> datetime | None:
        df = self.read()
        if df.empty:
            return None
        return df["filed_date"].max().to_pydatetime()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_fundamentals_store.py -q && uv run ruff check src/quant/data/fundamentals/store.py tests/data/test_fundamentals_store.py && uv run mypy src/quant/data/fundamentals/store.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/fundamentals/store.py tests/data/test_fundamentals_store.py
git commit -m "feat(fundamentals): incremental long-format store"
```

---

### Task 4: PIT alignment — `as_of_panel`

**Files:**
- Create: `src/quant/data/fundamentals/pit.py`
- Test: `tests/data/test_fundamentals_pit.py`

**Interfaces:**
- Consumes: `RECORD_COLS`.
- Produces: `as_of_panel(records: pd.DataFrame, dates: pd.DatetimeIndex, concept: str, *, mode: str = "last_known") -> pd.DataFrame` — a (dates × ticker) panel; cell = the value last filed on or before each date (forward-filled). `mode="last_known"` only in v1 (other modes raise `ValueError`).

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_fundamentals_pit.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.pit import as_of_panel


def _rec(ticker, end, filed, val) -> dict:  # type: ignore[no-untyped-def]
    return {
        "ticker": ticker, "cik": "1", "concept": "Assets",
        "period_end": pd.Timestamp(end, tz="UTC"), "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val), "form": "10-Q", "unit": "USD",
    }


def test_pit_integrity_value_invisible_before_filed() -> None:
    records = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-04-30", "2024-05-01", "2024-06-01"]).tz_localize("UTC")
    panel = as_of_panel(records, dates, "Assets")
    assert np.isnan(panel.loc["2024-04-30", "AAA"])  # filed_date is 05-01 → invisible on 04-30
    assert panel.loc["2024-05-01", "AAA"] == 110.0
    assert panel.loc["2024-06-01", "AAA"] == 110.0  # forward-filled


def test_last_known_uses_most_recent_filing() -> None:
    records = pd.DataFrame([
        _rec("AAA", "2023-12-31", "2024-02-01", 100),
        _rec("AAA", "2024-03-31", "2024-05-01", 110),
    ])
    dates = pd.to_datetime(["2024-03-01", "2024-05-02"]).tz_localize("UTC")
    panel = as_of_panel(records, dates, "Assets")
    assert panel.loc["2024-03-01", "AAA"] == 100.0  # only the Feb filing known yet
    assert panel.loc["2024-05-02", "AAA"] == 110.0  # newer filing supersedes


def test_unknown_mode_raises() -> None:
    import pytest
    with pytest.raises(ValueError):
        as_of_panel(pd.DataFrame(columns=["ticker", "concept", "period_end", "filed_date", "value"]),
                    pd.to_datetime(["2024-01-01"]).tz_localize("UTC"), "Assets", mode="future")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_fundamentals_pit.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.fundamentals.pit'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/fundamentals/pit.py
"""Point-in-time alignment of long-format fundamentals onto a trading-date axis.

For each ticker and date d, the value is the one last *filed on or before* d
(forward-filled until the next filing). This is the hard PIT invariant: a value is
never visible before its filed_date — so a strategy reading the panel only ever
sees what was public."""

from __future__ import annotations

import pandas as pd


def as_of_panel(
    records: pd.DataFrame, dates: pd.DatetimeIndex, concept: str, *, mode: str = "last_known"
) -> pd.DataFrame:
    if mode != "last_known":
        raise ValueError(f"mode {mode!r} not supported in v1 (only 'last_known')")
    sub = records[records["concept"] == concept]
    cols: dict[str, pd.Series] = {}
    for ticker, g in sub.groupby("ticker"):
        # value effective from each filing date = that filing's latest reported period
        g = g.sort_values(["filed_date", "period_end"])
        eff = g.groupby("filed_date")["value"].last()
        eff.index = pd.DatetimeIndex(eff.index)
        merged = eff.reindex(eff.index.union(dates)).sort_index().ffill()
        cols[str(ticker)] = merged.reindex(dates)
    if not cols:
        return pd.DataFrame(index=dates)
    return pd.DataFrame(cols, index=dates)[sorted(cols)]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_fundamentals_pit.py -q && uv run ruff check src/quant/data/fundamentals/pit.py tests/data/test_fundamentals_pit.py && uv run mypy src/quant/data/fundamentals/pit.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/fundamentals/pit.py tests/data/test_fundamentals_pit.py
git commit -m "feat(fundamentals): point-in-time as_of_panel (filed-date aligned)"
```

---

### Task 5: Fundamentals quality audit

**Files:**
- Create: `src/quant/data/fundamentals/quality.py`
- Test: `tests/data/test_fundamentals_quality.py`

**Interfaces:**
- Consumes: `Severity` from `quant.data.quality`, `GateResult` from `quant.experiment.gates`.
- Produces: `audit_fundamentals(records: pd.DataFrame, *, panel: pd.DataFrame | None = None, dates: pd.DatetimeIndex | None = None) -> list[GateResult]` — checks: schema/empty, PIT integrity (no value visible before filed_date when a panel+dates given), duplicate-key, non-finite values.

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_fundamentals_quality.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.pit import as_of_panel
from quant.data.fundamentals.quality import audit_fundamentals
from quant.data.quality import Severity


def _rec(ticker, end, filed, val) -> dict:  # type: ignore[no-untyped-def]
    return {
        "ticker": ticker, "cik": "1", "concept": "Assets",
        "period_end": pd.Timestamp(end, tz="UTC"), "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val), "form": "10-Q", "unit": "USD",
    }


def test_clean_records_pass() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-05-01", "2024-06-01"]).tz_localize("UTC")
    panel = as_of_panel(recs, dates, "Assets")
    res = audit_fundamentals(recs, panel=panel, dates=dates)
    assert all(g.severity is not Severity.FAIL for g in res)


def test_pit_violation_fails() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-04-30", "2024-05-01"]).tz_localize("UTC")
    panel = as_of_panel(recs, dates, "Assets").copy()
    panel.loc["2024-04-30", "AAA"] = 110.0  # inject a value before it was filed
    res = audit_fundamentals(recs, panel=panel, dates=dates)
    assert any(g.name == "pit_integrity" and g.severity is Severity.FAIL for g in res)


def test_nonfinite_value_fails() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", np.inf)])
    res = audit_fundamentals(recs)
    assert any(g.name == "finite_values" and g.severity is Severity.FAIL for g in res)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_fundamentals_quality.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.fundamentals.quality'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/fundamentals/quality.py
"""Quality gates for fundamentals. PIT integrity is the headline check: given the
aligned panel, no cell may be non-NaN on a date earlier than any record's filed_date
for that ticker (i.e. a value leaked before it was public)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS
from quant.data.quality import Severity
from quant.experiment.gates import GateResult

_KEY = ["ticker", "concept", "period_end", "filed_date"]


def audit_fundamentals(
    records: pd.DataFrame,
    *,
    panel: pd.DataFrame | None = None,
    dates: pd.DatetimeIndex | None = None,
) -> list[GateResult]:
    out: list[GateResult] = []

    if records.empty or list(records.columns)[: len(RECORD_COLS)] != RECORD_COLS:
        out.append(GateResult("schema", Severity.FAIL, "empty or wrong columns", {}))
        return out
    out.append(GateResult("schema", Severity.OK, "columns ok", {}))

    dups = int(records.duplicated(subset=_KEY).sum())
    out.append(
        GateResult(
            "duplicate_keys",
            Severity.FAIL if dups else Severity.OK,
            f"{dups} duplicate (ticker,concept,period_end,filed_date)",
            {"dups": dups},
        )
    )

    bad = int((~np.isfinite(records["value"].to_numpy())).sum())
    out.append(
        GateResult(
            "finite_values",
            Severity.FAIL if bad else Severity.OK,
            f"{bad} non-finite values",
            {"n_bad": bad},
        )
    )

    if panel is not None and dates is not None:
        violations = 0
        for ticker in panel.columns:
            first_filed = records.loc[records["ticker"] == ticker, "filed_date"].min()
            if pd.isna(first_filed):
                continue
            early = panel.loc[panel.index < first_filed, ticker]
            violations += int(early.notna().sum())
        out.append(
            GateResult(
                "pit_integrity",
                Severity.FAIL if violations else Severity.OK,
                f"{violations} cells visible before their filed_date",
                {"violations": violations},
            )
        )
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_fundamentals_quality.py -q && uv run ruff check src/quant/data/fundamentals/quality.py tests/data/test_fundamentals_quality.py && uv run mypy src/quant/data/fundamentals/quality.py`
Expected: 3 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/fundamentals/quality.py tests/data/test_fundamentals_quality.py
git commit -m "feat(fundamentals): quality audit incl. PIT-integrity gate"
```

---

### Task 6: Source registry

**Files:**
- Create: `src/quant/data/registry.py`
- Test: `tests/data/test_registry.py`

**Interfaces:**
- Produces: `register(market_full: str, mode: str, factory: Callable[[], object]) -> None`, `source_for(market_full: str, mode: str) -> object`, `clear()` (test helper). Raises `KeyError` for unknown (market_full, mode).

- [ ] **Step 1: Write the failing test**

```python
# tests/data/test_registry.py
from __future__ import annotations

import pytest

from quant.data import registry


def test_register_and_lookup() -> None:
    registry.clear()
    sentinel = object()
    registry.register("us.stock", "fundamentals", lambda: sentinel)
    assert registry.source_for("us.stock", "fundamentals") is sentinel


def test_unknown_raises() -> None:
    registry.clear()
    with pytest.raises(KeyError):
        registry.source_for("us.stock", "bars")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/data/test_registry.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'quant.data.registry'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/quant/data/registry.py
"""Declarative source registry keyed by (market_full, mode), replacing the
hardcoded if/else dispatch. Sources self-register so adding a source/mode is one
call, not an edit to a central function."""

from __future__ import annotations

from collections.abc import Callable

_REGISTRY: dict[tuple[str, str], Callable[[], object]] = {}


def register(market_full: str, mode: str, factory: Callable[[], object]) -> None:
    _REGISTRY[(market_full, mode)] = factory


def source_for(market_full: str, mode: str) -> object:
    key = (market_full, mode)
    if key not in _REGISTRY:
        raise KeyError(f"no source registered for {key}")
    return _REGISTRY[key]()


def clear() -> None:
    _REGISTRY.clear()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/data/test_registry.py -q && uv run ruff check src/quant/data/registry.py tests/data/test_registry.py && uv run mypy src/quant/data/registry.py`
Expected: 2 passed; ruff clean; mypy Success.

- [ ] **Step 5: Commit**

```bash
git add src/quant/data/registry.py tests/data/test_registry.py
git commit -m "feat(data): declarative source registry"
```

---

### Task 7: Generalize `run_experiment` to a data `bundle` + migrate call sites

**Files:**
- Modify: `src/quant/experiment/harness.py` (signal contract → bundle)
- Modify: `src/quant/experiment/gates.py` (`truncation_invariance_gate` → bundle)
- Modify: `tests/experiment/test_experiment_harness.py`, `tests/experiment/test_experiment_gates.py` (migrate signal signatures)
- Modify: `research/framework_demo.py`, `research/rerun_cross_sectional.py` (migrate)
- Test: `tests/experiment/test_experiment_bundle.py` (new — fundamentals-in-bundle integration)

**Interfaces:**
- Consumes: `as_of_panel`, gates, splits, `compute_metrics`.
- Produces:
  - `SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]` (bundle → weights). Bundle always has `"close"`; extra keys are PIT-aligned fundamental panels on the same index.
  - `run_experiment(signal_fn, bundle, *, family, lookback, holding, n_trials, ledger_root, ...)` where `bundle: dict[str, pd.DataFrame]`.
  - `truncation_invariance_gate(signal_fn, bundle, *, truncate=20, tol=1e-9)` — truncates **every** panel and checks invariance.

- [ ] **Step 1: Write the failing test**

```python
# tests/experiment/test_experiment_bundle.py
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment


def _panel(n=600, cols=6, seed=0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx, columns=[f"S{i}" for i in range(cols)],
    )


def value_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # long the cheapest (highest earnings_yield) — uses a fundamental panel, causal
    ey = bundle["earnings_yield"]
    top = ey.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def leaky_fundamental_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    ey = bundle["earnings_yield"].shift(-1)  # peeks at next-day fundamental
    top = ey.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def test_bundle_with_fundamentals_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    ey = pd.DataFrame(
        np.random.default_rng(1).normal(0.05, 0.02, close.shape),
        index=close.index, columns=close.columns,
    )
    res = run_experiment(
        value_signal, {"close": close, "earnings_yield": ey},
        family="value", lookback=1, holding=21, n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict in {"PASS", "REJECT"}


def test_truncation_gate_catches_fundamental_lookahead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    ey = pd.DataFrame(
        np.random.default_rng(1).normal(0.05, 0.02, close.shape),
        index=close.index, columns=close.columns,
    )
    res = run_experiment(
        leaky_fundamental_signal, {"close": close, "earnings_yield": ey},
        family="value", lookback=1, holding=21, n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/experiment/test_experiment_bundle.py -q`
Expected: FAIL — `run_experiment` still expects a DataFrame, not a dict (TypeError or signal gets a dict).

- [ ] **Step 3: Update `truncation_invariance_gate` to take a bundle**

Replace the body of `truncation_invariance_gate` in `src/quant/experiment/gates.py`:

```python
def truncation_invariance_gate(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    truncate: int = 20,
    tol: float = 1e-9,
) -> GateResult:
    """Recompute the signal on a future-truncated bundle (every panel cut to the same
    earlier dates); if values on shared dates change, the signal peeks ahead → FAIL."""
    trunc_bundle = {k: v.iloc[:-truncate] for k, v in bundle.items()}
    trunc = signal_fn(trunc_bundle)
    full = signal_fn(bundle).loc[trunc.index]
    finite_mismatch = int((full.notna().to_numpy() != trunc.notna().to_numpy()).sum())
    both = full.notna() & trunc.notna()
    vdiff = (full - trunc).abs().where(both)
    max_diff = float(np.nanmax(vdiff.to_numpy())) if bool(both.to_numpy().any()) else 0.0
    if finite_mismatch > 0 or max_diff > tol:
        return GateResult(
            "truncation_invariance",
            Severity.FAIL,
            f"signal changes when future bars removed (NaN-flips={finite_mismatch}, "
            f"max value diff={max_diff:.2e}) — lookahead",
            {"finite_mismatch": finite_mismatch, "max_diff": max_diff},
        )
    return GateResult("truncation_invariance", Severity.OK, "no lookahead", {"max_diff": max_diff})
```

Update the import line at the top of `gates.py` if needed (it already imports `Callable`, `np`, `pd`).

- [ ] **Step 4: Update `harness.py` to drive a bundle**

Replace `SignalFn`, `_oos_returns`, and `run_experiment` in `src/quant/experiment/harness.py`:

```python
SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def _oos_returns(
    signal_fn: SignalFn, bundle: dict[str, pd.DataFrame], embargo: int, n_folds: int, fee: float
) -> pd.Series:
    close = bundle["close"]
    pieces: list[pd.Series] = []
    rets = close.pct_change(fill_method=None)
    for _train, test in purged_embargo_split(close.index, n_folds=n_folds, embargo=embargo):
        win = {k: v.loc[: test.max()] for k, v in bundle.items()}
        w = signal_fn(win).shift(1).reindex(close.loc[: test.max()].index).fillna(0.0)
        w_test = w.loc[test]
        turnover = w_test.diff().abs().sum(axis=1).fillna(0.0)
        port = (w_test * rets.loc[test]).sum(axis=1) - turnover * fee
        pieces.append(port)
    return pd.concat(pieces) if pieces else pd.Series(dtype=float)


def run_experiment(
    signal_fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    ledger_root: Path,
    periods_per_year: int = 252,
    fee_bps: float = 5.0,
    n_folds: int = 5,
    exp_id: str | None = None,
) -> ExperimentResult:
    exp_id = exp_id or uuid.uuid4().hex[:12]
    embargo = max(int(lookback), int(holding))
    fee = fee_bps / 10_000.0
    close = bundle["close"]
    gates: list[GateResult] = [
        data_quality_gate(close),
        truncation_invariance_gate(signal_fn, bundle),
    ]
    oos = _oos_returns(signal_fn, bundle, embargo, n_folds, fee)
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    gates.append(deflated_sharpe_gate(oos, n_trials, periods_per_year=periods_per_year))
    gates.append(crowding_warn(family, root=ledger_root))
    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"
    ledger.record(
        {
            "exp_id": exp_id, "family": family, "verdict": verdict, "sharpe": float(sharpe),
            "lookback": int(lookback), "holding": int(holding), "n_trials": int(n_trials),
            **{f"gate_{g.name}": g.severity.value for g in gates},
        },
        root=ledger_root,
    )
    return ExperimentResult(exp_id, verdict, float(sharpe), gates, {"max_dd": metrics.max_drawdown})
```

- [ ] **Step 5: Migrate the existing call sites**

In `tests/experiment/test_experiment_harness.py`: change each signal to take `bundle` and read `bundle["close"]`, and each `run_experiment(fn, panel, ...)` to `run_experiment(fn, {"close": panel}, ...)`. Example for `momentum_weights`:

```python
def momentum_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(20, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
```

(Apply the same `bundle["close"]` change to `leaky_weights`; wrap all three `run_experiment(... _panel() ...)` calls as `{"close": _panel()}` / `{"close": p}`.)

In `tests/experiment/test_experiment_gates.py`: `causal_signal`/`leaky_signal` take `bundle` and read `bundle["close"]`; calls become `truncation_invariance_gate(causal_signal, {"close": _panel()})`.

In `research/framework_demo.py` and `research/rerun_cross_sectional.py`: each `signal_fn(close)` becomes `signal_fn(bundle)` reading `bundle["close"]`, and `run_experiment(fn, clean, ...)` becomes `run_experiment(fn, {"close": clean}, ...)`.

- [ ] **Step 6: Run the full suite + lint + types**

Run: `uv run pytest -q && uv run ruff check src/quant/experiment tests/test_experiment_*.py && uv run mypy src/quant/experiment`
Expected: all pass; ruff clean; mypy Success. (Fix any missed call site the failures point to.)

- [ ] **Step 7: Commit**

```bash
git add src/quant/experiment/harness.py src/quant/experiment/gates.py tests/experiment/test_experiment_harness.py tests/experiment/test_experiment_gates.py tests/experiment/test_experiment_bundle.py research/framework_demo.py research/rerun_cross_sectional.py
git commit -m "feat(experiment): generalize run_experiment to a data bundle (price + fundamentals)"
```

---

## Self-Review

**Spec coverage:**
- §4.1 schema + FundamentalSource → Task 1 ✓
- §4.2 EDGAR source (companyfacts direct, per-filing, no "latest") → Task 2 ✓
- §4.3 FundamentalStore incremental → Task 3 ✓
- §4.4 pit.as_of_panel (last_known, PIT integrity) → Task 4 ✓
- §4.6 audit_fundamentals (PIT integrity, finite, dup) → Task 5 ✓ (staleness/unit checks trimmed as YAGNI for v1; PIT integrity is the headline)
- §4.5 registry → Task 6 ✓
- §4.7 harness bundle + truncation over bundle + migrate → Task 7 ✓
- §4.8 versioned artifact → reuses existing `data.artifacts.build_artifact` unchanged (no new task) ✓
- §9 demo value factor → covered by Task 7's `test_bundle_with_fundamentals_runs` (earnings-yield value signal). A real-EDGAR end-to-end demo script is deferred to execution follow-up, not a unit task (would hit network).

**Placeholder scan:** no TBD/TODO; every code step has complete code. ✓

**Type consistency:** `RECORD_COLS`, `empty_records`, `FundamentalSource.fetch(tickers, concepts, start, end)`, `parse_companyfacts(payload, ticker, cik, concepts)`, `FundamentalStore.{write,read,latest_filed}`, `as_of_panel(records, dates, concept, mode)`, `audit_fundamentals(records, panel, dates)`, `register/source_for/clear`, `SignalFn = Callable[[dict], DataFrame]`, `run_experiment(signal_fn, bundle, ...)` — consistent across tasks. ✓

**Known v1 trims (surfaced):** quality drops staleness/unit-consistency checks (YAGNI; PIT integrity + finite + dup suffice for v1); `as_of_panel` implements only `last_known` (first_announced for SUE-PEAD is a v1.1 follow-up); EDGAR uses direct companyfacts JSON (edgartools swap deferred, same `FundamentalSource` interface); a `fundamentals` extra / dependency add is unnecessary in v1 (requests is already a dep).
