"""CLI: quant openbb probe (offline snapshot)."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from quant.cli import cli


def test_openbb_probe_snapshot(tmp_path: Path) -> None:
    snap = tmp_path / "cov.json"
    snap.write_text(
        json.dumps({"providers": {"fred": ["economy"], "yfinance": ["equity"]}}),
        encoding="utf-8",
    )
    result = CliRunner().invoke(cli, ["openbb", "probe", "--snapshot", str(snap)])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["n_providers"] == 2
    assert "fred" in payload["providers"]
