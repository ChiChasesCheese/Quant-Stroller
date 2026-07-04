"""Vault display layer (quant.app.views vault_*) — pure, testable without Streamlit."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant import vault
from quant.app.views import vault_equity_curves, vault_factor_table, vault_strategy_table


def _seed(root: Path) -> None:
    values = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2024-01-02", "2024-01-02"]),
            "instrument": ["AAA", "BBB"],
            "value": [0.1, 0.2],
        }
    )
    vault.save_factor(
        values,
        vault.FactorMeta(
            factor_id="f1",
            name="f1",
            recipe="Std(ret,20)",
            universe="u",
            metrics={"rank_ic": 0.02, "rank_icir": 0.1, "n_days": 100.0},
        ),
        root=root,
    )
    eq = pd.Series([1.0, 1.1], index=pd.to_datetime(["2024-01-02", "2024-01-03"]), name="equity")
    vault.save_strategy(
        eq,
        vault.StrategyMeta(
            strategy_id="f1__ls",
            name="f1 ls",
            factor_ids=["f1"],
            exp_id="e1",
            metrics={"sharpe": 0.8},
            extra={"verdict": "REJECT"},
        ),
        root=root,
    )


def test_vault_tables_and_curves(tmp_path: Path) -> None:
    _seed(tmp_path)
    ft = vault_factor_table(tmp_path)
    assert list(ft["factor_id"]) == ["f1"]
    assert ft.iloc[0]["rank_ic"] == 0.02

    st = vault_strategy_table(tmp_path)
    assert st.iloc[0]["strategy_id"] == "f1__ls"
    assert st.iloc[0]["verdict"] == "REJECT"
    assert st.iloc[0]["sharpe"] == 0.8

    curves = vault_equity_curves(tmp_path)
    assert list(curves.columns) == ["f1__ls"]
    assert len(curves) == 2


def test_vault_tables_empty_root(tmp_path: Path) -> None:
    assert vault_factor_table(tmp_path / "nope").empty
    assert vault_strategy_table(tmp_path / "nope").empty
    assert vault_equity_curves(tmp_path / "nope").empty
