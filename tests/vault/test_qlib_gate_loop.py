"""qlib pipeline survivors → gate_vault_factor → ledger (unattended loop).

Hermetic: synthetic vault factors + synthetic close panel. No fornax / qlib / network.
Contract under test:
- dry-run plans every factor with n_trials from mine meta, writes nothing to ledger
- wet run calls gate_vault_factor (never bypasses gates) and records ledger rows
- n_trials provenance is the mining campaign's n_candidates, not 1
- already-ledgered exp_ids are skipped (idempotent cron re-entry)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from quant import vault
from quant.experiment.ledger import load_ledger
from quant.experiment.qlib_gate_loop import (
    SYNTHETIC_RECIPE_NAME,
    GateLoopResult,
    plan_vault_gates,
    run_qlib_gate_loop,
    seed_synthetic_vault,
)


def _close(n: int = 400, k: int = 6, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=n)
    cols = [f"S{i}" for i in range(k)]
    rets = rng.normal(0.0003, 0.012, (n, k))
    return pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=cols)


def _save_factor(
    close: pd.DataFrame,
    root: Path,
    *,
    factor_id: str,
    n_candidates: int,
    rank_ic: float = 0.03,
) -> str:
    panel = close.pct_change(20, fill_method=None)
    long = (
        panel.rename_axis(index="datetime", columns="instrument")
        .stack()
        .rename("value")
        .reset_index()
    )
    vault.save_factor(
        long,
        vault.FactorMeta(
            factor_id=factor_id,
            name=factor_id.split("__", 1)[-1],
            family="qlib_expr",
            source="qlib",
            universe="synthetic",
            metrics={"rank_ic": rank_ic},
            extra={"n_candidates": n_candidates},
        ),
        root=root,
    )
    return factor_id


def test_plan_vault_gates_reads_n_candidates(tmp_path: Path) -> None:
    close = _close()
    root = tmp_path / "vault"
    _save_factor(close, root, factor_id="syn__mom20", n_candidates=5)
    _save_factor(close, root, factor_id="syn__vol20", n_candidates=5, rank_ic=-0.04)
    planned = plan_vault_gates(vault_root=root)
    assert {p.factor_id for p in planned} == {"syn__mom20", "syn__vol20"}
    assert all(p.n_trials == 5 for p in planned)
    by_id = {p.factor_id: p for p in planned}
    assert by_id["syn__mom20"].ascending is False
    assert by_id["syn__vol20"].ascending is True  # negative IC → long low scores


def test_dry_run_writes_no_ledger(tmp_path: Path) -> None:
    close = _close()
    vault_root = tmp_path / "vault"
    ledger_root = tmp_path / "ledger"
    _save_factor(close, vault_root, factor_id="syn__mom20", n_candidates=4)
    out = run_qlib_gate_loop(
        {"close": close},
        vault_root=vault_root,
        ledger_root=ledger_root,
        dry_run=True,
        lookback=20,
        holding=21,
    )
    assert isinstance(out, GateLoopResult)
    assert out.dry_run is True
    assert len(out.planned) == 1
    assert out.planned[0].n_trials == 4
    assert out.results == []
    assert not ledger_root.exists() or load_ledger(ledger_root).empty


def test_wet_run_gates_and_records_n_trials(tmp_path: Path) -> None:
    close = _close()
    vault_root = tmp_path / "vault"
    ledger_root = tmp_path / "ledger"
    _save_factor(close, vault_root, factor_id="syn__mom20", n_candidates=9)
    out = run_qlib_gate_loop(
        {"close": close},
        vault_root=vault_root,
        ledger_root=ledger_root,
        dry_run=False,
        lookback=20,
        holding=21,
        persist_strategy=False,
    )
    assert out.dry_run is False
    assert len(out.results) == 1
    res = out.results[0]
    assert res.verdict in {"PASS", "REJECT"}
    assert res.detail["n_trials"] == 9
    assert res.gates  # real funnel, not a bypass stub
    led = load_ledger(ledger_root)
    assert len(led) == 1
    assert led.iloc[0]["exp_id"] == out.planned[0].exp_id


def test_idempotent_skips_ledgered(tmp_path: Path) -> None:
    close = _close()
    vault_root = tmp_path / "vault"
    ledger_root = tmp_path / "ledger"
    _save_factor(close, vault_root, factor_id="syn__mom20", n_candidates=3)
    first = run_qlib_gate_loop(
        {"close": close},
        vault_root=vault_root,
        ledger_root=ledger_root,
        lookback=20,
        holding=21,
        persist_strategy=False,
    )
    assert len(first.results) == 1
    second = run_qlib_gate_loop(
        {"close": close},
        vault_root=vault_root,
        ledger_root=ledger_root,
        lookback=20,
        holding=21,
        persist_strategy=False,
    )
    assert second.results == []
    assert first.planned[0].exp_id in second.skipped
    assert len(load_ledger(ledger_root)) == 1


def test_seed_synthetic_vault_matches_recipe_name(tmp_path: Path) -> None:
    close = _close()
    vault_root = tmp_path / "vault"
    ids = seed_synthetic_vault(close, vault_root=vault_root, n_candidates=3)
    assert ids
    assert all(i.startswith(f"{SYNTHETIC_RECIPE_NAME}__") for i in ids)
    planned = plan_vault_gates(vault_root=vault_root)
    assert {p.n_trials for p in planned} == {3}


def test_no_bypass_kwargs(tmp_path: Path) -> None:
    """Cron loop must not expose a skip-gates / force-verdict escape hatch."""
    import inspect

    from quant.experiment import qlib_gate_loop as mod

    sig = inspect.signature(mod.run_qlib_gate_loop)
    banned = {"skip_gates", "bypass_gates", "force_verdict", "verdict"}
    assert banned.isdisjoint(sig.parameters)


def test_synthetic_recipe_yaml_loads() -> None:
    """Committed hermetic recipe shape — expressions + synthetic bundle marker.

    Parsed with PyYAML (main env); qlib_lab's Recipe loader is covered in qlab tests.
    """
    recipe_path = (
        Path(__file__).resolve().parents[2]
        / "qlib_lab"
        / "configs"
        / "synthetic_gate_hermetic.yaml"
    )
    raw = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
    assert raw["name"] == SYNTHETIC_RECIPE_NAME
    assert len(raw["expressions"]) >= 2
    assert raw["bundle"]["source"] == "synthetic"
