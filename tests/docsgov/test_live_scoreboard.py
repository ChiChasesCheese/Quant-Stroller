"""live_research scoreboard page must project ledger at build time — never a hand-edited table."""

from __future__ import annotations

import pandas as pd
import pytest

pytest.importorskip("mkdocs", reason="docs extra not installed")

from mkdocs_hooks import live_research


def test_gen_scoreboard_uses_scoreboard_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    led = pd.DataFrame(
        [
            {
                "exp_id": "e1",
                "family": "demo_fam",
                "verdict": "REJECT",
                "sharpe": 0.1,
                "market": "us.stock",
                "stack": "alpha",
                "gate_deflated_sharpe": "fail",
                "n_trials": 2,
            }
        ]
    )
    seen: dict[str, object] = {}

    def _load(_root: object, **kwargs: object) -> pd.DataFrame:
        seen.update(kwargs)
        return led

    monkeypatch.setattr("quant.experiment.ledger.load_ledger", _load)
    page = live_research._gen_scoreboard()
    assert "研究记分板" in page
    assert "不要手改表体" in page
    assert "demo_fam" in page
    # A docs build is a display surface: one unreadable parquet must not blank the whole page
    # (qs-e1nu.23). The billing path does not pass this.
    assert seen == {"tolerate_unreadable": True}


def test_gen_scoreboard_degrades_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(_root: object, **_kwargs: object) -> pd.DataFrame:
        raise RuntimeError("ledger unavailable")

    monkeypatch.setattr("quant.experiment.ledger.load_ledger", _boom)
    page = live_research._gen_scoreboard()
    assert "无法生成" in page
    assert "RuntimeError" in page
