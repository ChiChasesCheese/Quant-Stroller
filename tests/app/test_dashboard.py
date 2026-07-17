"""Headless smoke test for the Streamlit research console (streamlit.testing AppTest).

The dashboard is a thin shell over the tested :mod:`quant.reports`; this test proves the
SHELL itself renders end-to-end — every tab executes, no exception — with the baseline loader
patched to a synthetic panel (fast, offline) and DuckDB stubbed empty (the market tab must
degrade to an info message, not kill the app).
"""

from __future__ import annotations

from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

DASHBOARD = "src/quant/app/dashboard.py"


def _fake_panels() -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2018-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    cols = [f"S{i:02d}" for i in range(15)]
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (400, 15)), axis=0), index=idx, columns=cols
    )
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (400, 15)), index=idx, columns=cols)
    return {"close": close, "open": close, "volume": volume}


class _EmptyStore:
    def __init__(self, *a: object, **k: object) -> None: ...

    def symbols(self) -> list[str]:
        return []


def test_dashboard_renders_every_tab(synthetic_baseline_cache: object) -> None:
    with (
        patch("quant.data.baseline.load_us_stock_panels", return_value=_fake_panels()),
        patch("quant.data.storage.duckdb_store.DuckDBStore", _EmptyStore),
    ):
        at = AppTest.from_file(DASHBOARD, default_timeout=120).run()
    assert not at.exception, at.exception
    # all seven tabs exist and the research tabs produced their headline metrics.
    assert len(at.tabs) == 7
    metric_labels = {m.label for m in at.metric}
    assert "因子 PnL 占比" in metric_labels
    assert "年化单边换手" in metric_labels
    # with DuckDB empty the market tab falls back to the baseline cache (a real symbol
    # picker renders instead of the old "no data" dead end) — this is the prod behavior.
    assert len(at.selectbox) >= 1
    assert any(str(v).startswith("us.stock.") for v in at.selectbox[0].options[:3])
    # the changelog tab renders the committed docs/changelog.md — the 2026-07-06 alpha
    # pipeline entry must be visible in the deployed app.
    body = " ".join(str(md.value) for md in at.markdown)
    assert "2026-07-06" in body
    assert "Alpha 自动化流水线" in body
