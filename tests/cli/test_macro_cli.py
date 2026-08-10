"""CLI smoke tests for the macro commands — no network."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
from click.testing import CliRunner

from quant.cli import cli


def test_macro_lists_catalog() -> None:
    result = CliRunner().invoke(cli, ["macro"])
    assert result.exit_code == 0
    for sid in ("UST10Y", "VIX", "HYG", "BTC", "ETH"):
        assert sid in result.output


def test_macro_ingest_invokes_loader() -> None:
    fake = pd.DataFrame(
        {
            "series_id": ["UST10Y", "UST10Y"],
            "date": pd.to_datetime(["2024-06-03", "2024-06-04"], utc=True),
            "value": [4.4, 4.33],
        }
    )
    with patch("quant.data.commands.load_macro", return_value=fake) as loader:
        result = CliRunner().invoke(cli, ["macro-ingest", "-s", "UST10Y", "--start", "2024-06-01"])
    assert result.exit_code == 0, result.output
    loader.assert_called_once()
    assert "UST10Y" in result.output
    assert "2" in result.output  # row count reported


def test_macro_ingest_rejects_unknown_series() -> None:
    result = CliRunner().invoke(cli, ["macro-ingest", "-s", "NOPE", "--start", "2024-06-01"])
    assert result.exit_code != 0
