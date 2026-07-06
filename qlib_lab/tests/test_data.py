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


def test_stage_ohlcv_panels(tmp_path: Path) -> None:
    from qlab.data import stage_ohlcv_panels

    idx = pd.bdate_range("2023-01-02", periods=20, tz="UTC")
    mk = lambda base: pd.DataFrame(  # noqa: E731
        {"000001.XSHE": range(base, base + 20), "600000.XSHG": range(base + 5, base + 25)},
        index=idx,
        dtype=float,
    )
    panels = {
        "open": mk(10),
        "high": mk(11),
        "low": mk(9),
        "close": mk(10),
        "volume": mk(1000),
    }
    written = stage_ohlcv_panels(panels, tmp_path)
    assert sorted(p.name for p in written) == ["000001.XSHE.csv", "600000.XSHG.csv"]
    df = pd.read_csv(tmp_path / "000001.XSHE.csv")
    assert list(df.columns) == STAGE_COLS
    assert (df["high"] >= df["low"]).all()
    assert df["volume"].iloc[0] == 1000.0


def test_stage_ohlcv_panels_missing_field(tmp_path: Path) -> None:
    from qlab.data import stage_ohlcv_panels

    with pytest.raises(ValueError, match="volume"):
        stage_ohlcv_panels({"close": pd.DataFrame()}, tmp_path)


def test_pipeline_cli_end_to_end(tmp_path: Path) -> None:
    """One command: panel parquet -> staging -> bundle -> mining -> vault."""
    from click.testing import CliRunner

    from qlab.cli import main as qlab_main

    idx = pd.bdate_range("2022-01-03", periods=300)
    rng = __import__("numpy").random.default_rng(5)
    close = pd.DataFrame(
        100 * rng.lognormal(0.0002, 0.01, (300, 4)).cumprod(axis=0),
        index=idx,
        columns=["AA", "BB", "CC", "DD"],
    )
    pq = tmp_path / "close.parquet"
    close.to_parquet(pq)

    recipe = tmp_path / "r.yaml"
    recipe.write_text(
        f"""
name: pipedemo
universe: pipe4
instruments: all
start: "2022-01-03"
end: "2023-02-28"
ic_threshold: 0.0
expressions:
  mom5: "Ref($close,5)/$close-1"
bundle:
  source: panel
  parquet: {pq}
  staging: {tmp_path / "staging"}
  qlib_dir: {tmp_path / "bundle"}
""",
        encoding="utf-8",
    )
    vault_root = tmp_path / "vault"
    res = CliRunner().invoke(
        qlab_main, ["pipeline", "--recipe", str(recipe), "--vault-root", str(vault_root)]
    )
    assert res.exit_code == 0, res.output
    assert "1/1 persisted" in res.output
    from quant import vault

    assert vault.list_factors(root=vault_root).iloc[0]["factor_id"] == "pipedemo__mom5"


def test_pipeline_cli_requires_bundle_block(tmp_path: Path) -> None:
    from click.testing import CliRunner

    from qlab.cli import main as qlab_main

    recipe = tmp_path / "r.yaml"
    recipe.write_text(
        'name: x\ninstruments: all\nstart: "2022-01-03"\nend: "2022-06-30"\n', encoding="utf-8"
    )
    res = CliRunner().invoke(qlab_main, ["pipeline", "--recipe", str(recipe)])
    assert res.exit_code != 0
    assert "bundle missing" in res.output


def test_stage_lake_cli(tmp_path: Path) -> None:
    """stage-lake pulls from the EODHD L0 lake on the ADJUSTED basis: a 2:1 split
    that is a phantom -50% in the vendor's raw close must be smooth in the staged
    CSV (the WMT lesson, pinned at the lab's data entrance too)."""
    import json

    from click.testing import CliRunner

    from qlab.cli import main as qlab_main

    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-04"],
            "open": [99.0, 101.0, 50.5],
            "high": [101.0, 103.0, 51.5],
            "low": [98.0, 100.0, 50.0],
            "close": [100.0, 102.0, 51.0],
            "adjusted_close": [50.0, 51.0, 51.0],
            "volume": [1000, 1100, 2400],
        }
    ).to_parquet(eod / "SPLITCO.parquet", index=False)
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    lists.joinpath("US.json").write_text(json.dumps([{"Code": "SPLITCO", "Type": "Common Stock"}]))
    lists.joinpath("US_delisted.json").write_text("[]")

    staging = tmp_path / "staging"
    # explicit --codes routes to the L1 lake_bars path (adjusted basis); the US no-codes
    # path goes through the L2 SP500-PIT universe, which a synthetic ticker isn't part of.
    res = CliRunner().invoke(
        qlab_main,
        [
            "stage-lake",
            "--staging",
            str(staging),
            "--lake-root",
            str(tmp_path),
            "--codes",
            "SPLITCO",
        ],
    )
    assert res.exit_code == 0, res.output
    staged = pd.read_csv(staging / "SPLITCO.csv")
    assert list(staged.columns) == STAGE_COLS
    rets = staged["close"].pct_change().dropna()
    assert rets.abs().max() < 0.03, f"phantom split return leaked into staging: {rets.tolist()}"
