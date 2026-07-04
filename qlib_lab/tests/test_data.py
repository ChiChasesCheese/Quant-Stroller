"""qlab.data — staging contract and bundle round-trip through qlib's own reader."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from conftest import synthetic_bars

from qlab.data import STAGE_COLS, init_qlib, stage_bars, stage_close_panel


def test_stage_bars_schema(tmp_path: Path) -> None:
    written = stage_bars(synthetic_bars(days=30), tmp_path)
    assert len(written) == 4
    df = pd.read_csv(written[0])
    assert list(df.columns) == STAGE_COLS
    assert (df["factor"] == 1.0).all()
    assert df["date"].str.match(r"\d{4}-\d{2}-\d{2}").all()


def test_stage_bars_rejects_missing_columns(tmp_path: Path) -> None:
    bad = {"AAA": pd.DataFrame({"ts": [], "close": []})}
    with pytest.raises(ValueError, match="missing columns"):
        stage_bars(bad, tmp_path)


def test_stage_close_panel_collapses_ohlc(tmp_path: Path) -> None:
    idx = pd.bdate_range("2023-01-02", periods=10, tz="UTC")
    close = pd.DataFrame({"XX": range(10, 20), "YY": range(20, 30)}, index=idx, dtype=float)
    written = stage_close_panel(close, tmp_path)
    df = pd.read_csv(written[0])
    assert (df["open"] == df["close"]).all()
    assert (df["volume"] == 0.0).all()


def test_bundle_layout(bundle: Path) -> None:
    assert (bundle / "calendars" / "day.txt").is_file()
    assert (bundle / "instruments" / "all.txt").is_file()
    assert (bundle / "features" / "aaa" / "close.day.bin").is_file()


def test_expression_engine_roundtrip(bundle: Path) -> None:
    init_qlib(bundle)
    from qlib.data import D

    feat = D.features(["AAA", "BBB"], ["$close", "Ref($close,5)/$close-1"], start_time="2022-06-01")
    assert feat.shape[1] == 2
    assert not feat["$close"].isna().all()


def test_stage_panel_cli(tmp_path: Path) -> None:
    from click.testing import CliRunner

    from qlab.cli import main as qlab_main

    idx = pd.bdate_range("2023-01-02", periods=40)
    close = pd.DataFrame({"XX": range(10, 50), "YY": range(20, 60)}, index=idx, dtype=float)
    pq = tmp_path / "close.parquet"
    close.to_parquet(pq)

    staging = tmp_path / "staging"
    res = CliRunner().invoke(
        qlab_main, ["stage-panel", "--parquet", str(pq), "--staging", str(staging)]
    )
    assert res.exit_code == 0, res.output
    assert sorted(p.name for p in staging.glob("*.csv")) == ["XX.csv", "YY.csv"]
