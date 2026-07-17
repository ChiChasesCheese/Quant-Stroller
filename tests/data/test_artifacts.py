from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.artifacts import build_artifact, clean_panel, load_artifact


def _panel() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=100, freq="B", tz="UTC")
    return pd.DataFrame({"A": np.linspace(100, 120, 100), "B": np.linspace(50, 60, 100)}, index=idx)


def test_clean_removes_spike_and_reversal_keeps_real_gap() -> None:
    p = _panel()
    p.iloc[50, 0] = p.iloc[49, 0] * 8.0  # corrupt spike...
    p.iloc[51, 0] = p.iloc[49, 0] * 1.001  # ...that reverses next bar
    p.iloc[70, 1] = p.iloc[69, 1] * 1.6  # real one-way earnings gap (mild reversal)
    cleaned, n, _dropped = clean_panel(p)
    assert n >= 1
    assert np.isnan(cleaned.iloc[50, 0])  # corrupt spike removed
    assert not np.isnan(cleaned.iloc[70, 1])  # real gap kept


def test_clean_drops_pervasively_corrupt_ticker() -> None:
    # Column A is a garbage feed: several impossible >100% jumps. The whole ticker
    # is dropped; the clean ticker B is untouched.
    p = _panel()
    p.iloc[20, 0] = p.iloc[19, 0] * 50
    p.iloc[40, 0] = p.iloc[39, 0] * 80
    p.iloc[60, 0] = p.iloc[59, 0] * 30
    cleaned, _n, dropped = clean_panel(p)
    assert dropped == ["A"]
    assert cleaned["A"].isna().all()
    assert not cleaned["B"].isna().any()


def test_build_and_load_artifact_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    manifest = build_artifact(_panel(), name="test_uni", root=tmp_path)
    assert "version" in manifest and manifest["n_removed"] >= 0
    loaded = load_artifact("test_uni", manifest["version"], root=tmp_path)
    assert loaded.shape == _panel().shape


def test_version_hash_is_deterministic(tmp_path) -> None:  # type: ignore[no-untyped-def]
    m1 = build_artifact(_panel(), name="u", root=tmp_path)
    m2 = build_artifact(_panel(), name="u", root=tmp_path)
    assert m1["version"] == m2["version"]
