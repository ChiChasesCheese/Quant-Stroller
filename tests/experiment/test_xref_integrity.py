"""ledger/vault cross-reference integrity gate.

The gate audits research artifact stores that docsgov deliberately does not cover:
vault objects must point at existing ledger/vault IDs, family alias debt must be
registered in config, and ledger ``stack`` values must stay within the canonical
strategy stack.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant import vault
from quant.experiment.ledger import record
from quant.experiment.xref import check_xref


def _equity() -> pd.Series:
    return pd.Series(
        [1.0, 1.01],
        index=pd.to_datetime(["2024-01-02", "2024-01-03"]),
        name="equity",
    )


def _kinds(root: Path, vault_root: Path, alias_config: Path | None = None) -> set[str]:
    return {
        finding.kind
        for finding in check_xref(
            ledger_root=root,
            vault_root=vault_root,
            alias_config=alias_config,
        )
    }


def test_dangling_vault_refs_are_findings(tmp_path: Path) -> None:
    ledger_root = tmp_path / "ledger"
    vault_root = tmp_path / "vault"
    record({"exp_id": "present", "family": "mom", "sharpe": 0.1}, root=ledger_root)

    vault.save_strategy(
        _equity(),
        vault.StrategyMeta(
            strategy_id="strat_bad",
            name="bad strategy",
            factor_ids=["missing_factor"],
            exp_id="missing_exp",
        ),
        root=vault_root,
    )
    vault.save_book(
        _equity(),
        vault.BookMeta(
            book_id="book_bad",
            name="bad book",
            strategy_ids=["missing_strategy"],
        ),
        root=vault_root,
    )

    assert {
        "dangling-vault-exp",
        "dangling-vault-factor",
        "dangling-vault-strategy",
    } <= _kinds(ledger_root, vault_root)


def test_unregistered_family_alias_pair_is_a_finding(tmp_path: Path) -> None:
    ledger_root = tmp_path / "ledger"
    vault_root = tmp_path / "vault"
    alias_config = tmp_path / "family_aliases.json"
    alias_config.write_text(json.dumps({"alias_groups": []}), encoding="utf-8")
    record({"exp_id": "e1", "family": "mvt_mom", "sharpe": 0.1}, root=ledger_root)
    record(
        {"exp_id": "e2", "family": "macro_vol_target_momentum", "sharpe": 0.2},
        root=ledger_root,
    )

    assert "unregistered-family-alias" in _kinds(ledger_root, vault_root, alias_config)


def test_registered_family_alias_pair_passes(tmp_path: Path) -> None:
    ledger_root = tmp_path / "ledger"
    vault_root = tmp_path / "vault"
    alias_config = tmp_path / "family_aliases.json"
    alias_config.write_text(
        json.dumps(
            {
                "alias_groups": [
                    {
                        "canonical": "macro_vol_target_momentum",
                        "aliases": ["mvt_mom"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    record({"exp_id": "e1", "family": "mvt_mom", "sharpe": 0.1}, root=ledger_root)
    record(
        {"exp_id": "e2", "family": "macro_vol_target_momentum", "sharpe": 0.2},
        root=ledger_root,
    )

    assert "unregistered-family-alias" not in _kinds(ledger_root, vault_root, alias_config)


def test_illegal_stack_is_a_finding(tmp_path: Path) -> None:
    ledger_root = tmp_path / "ledger"
    vault_root = tmp_path / "vault"
    record(
        {
            "exp_id": "bad_stack",
            "family": "mom",
            "sharpe": 0.1,
            "stack": "mezzanine",
        },
        root=ledger_root,
    )

    assert "illegal-stack" in _kinds(ledger_root, vault_root)


def test_empty_stores_are_findings_not_a_vacuous_pass(tmp_path: Path) -> None:
    """A renamed/missing ledger or vault root must surface, not silently green the gate."""
    kinds = _kinds(tmp_path / "no_ledger", tmp_path / "no_vault")
    assert {"empty-ledger", "empty-vault"} <= kinds


_REPO = Path(__file__).resolve().parents[2]


def test_committed_ledger_vault_xref_is_clean() -> None:
    """Hard gate: the committed ledger + research/vault stay xref-clean (qs-4ly).

    qs-ldg / ADR-0009: the ledger the REPO carries is now the derived single-file snapshot
    (the canonical per-run log lives outside the worktree). The legacy directory remains the
    fallback for checkouts predating the migration. Auditing the developer's machine-local
    canonical ledger would make this gate depend on how much research that box had done —
    CI must only police what the repo itself ships."""
    snapshot = _REPO / "research" / "ledger_snapshot.parquet"
    legacy = _REPO / "research" / "ledger"
    findings = check_xref(
        ledger_root=snapshot if snapshot.exists() else legacy,
        vault_root=_REPO / "research" / "vault",
    )
    assert findings == [], findings
