"""Cross-reference integrity checks for experiment ledger and vault artifacts.

This gate intentionally lives outside ``quant.docsgov``: it validates research
artifact stores (ledger/vault/config), not documentation references, and can use
the regular quant runtime dependencies.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from quant import vault
from quant.experiment.family_aliases import (
    DEFAULT_ALIAS_CONFIG,
    registered_alias_pairs,
)
from quant.experiment.ledger import STACKS, load_ledger

KNOWN_FAMILY_ALIAS_PAIRS: tuple[tuple[str, str], ...] = (("mvt_mom", "macro_vol_target_momentum"),)


@dataclass(frozen=True)
class Finding:
    """One broken cross-reference or semantic xref invariant."""

    kind: str
    subject: str
    detail: str


def check_xref(
    *,
    ledger_root: Path,
    vault_root: Path,
    alias_config: Path | None = None,
    known_alias_pairs: Iterable[tuple[str, str]] = KNOWN_FAMILY_ALIAS_PAIRS,
) -> list[Finding]:
    """Return ledger/vault/config cross-reference findings.

    Covered invariants:
    - the ledger and vault stores exist and are non-empty (an empty store makes every
      other check vacuously green — a renamed root must be a finding, not a pass);
    - vault strategy ``exp_id`` values point at existing ledger rows;
    - vault strategy ``factor_ids`` and book ``strategy_ids`` point at existing vault objects;
    - known family alias pairs are registered when both names appear as ledger families;
    - explicit ledger ``stack`` values are one of ``STACKS``.
    """

    ledger = load_ledger(ledger_root)
    findings: list[Finding] = []

    if ledger.empty:
        findings.append(
            Finding(
                "empty-ledger",
                str(ledger_root),
                f"ledger root {ledger_root} has no rows; ledger-side xref checks are vacuous",
            )
        )
    if (
        vault.list_strategies(root=vault_root).empty
        and vault.list_factors(root=vault_root).empty
        and vault.list_books(root=vault_root).empty
    ):
        findings.append(
            Finding(
                "empty-vault",
                str(vault_root),
                f"vault root {vault_root} has no objects; vault-side xref checks are vacuous",
            )
        )

    findings.extend(_check_strategy_refs(ledger, vault_root))
    findings.extend(_check_book_refs(vault_root))
    findings.extend(
        _check_family_aliases(
            ledger,
            alias_config=alias_config or DEFAULT_ALIAS_CONFIG,
            known_alias_pairs=known_alias_pairs,
        )
    )
    findings.extend(_check_stacks(ledger))
    return findings


def _check_strategy_refs(ledger: pd.DataFrame, vault_root: Path) -> list[Finding]:
    ledger_exp_ids = _string_set(ledger.get("exp_id", pd.Series(dtype=object)))
    factor_ids = _string_set(
        vault.list_factors(root=vault_root).get("factor_id", pd.Series(dtype=object))
    )
    strategies = vault.list_strategies(root=vault_root)

    findings: list[Finding] = []
    for _, row in strategies.iterrows():
        strategy_id = _string_value(row.get("strategy_id")) or "<unknown-strategy>"

        exp_id = _string_value(row.get("exp_id"))
        if exp_id and exp_id not in ledger_exp_ids:
            findings.append(
                Finding(
                    "dangling-vault-exp",
                    strategy_id,
                    f"strategy {strategy_id!r} references missing ledger exp_id {exp_id!r}",
                )
            )

        for factor_id in _string_list(row.get("factor_ids")):
            if factor_id not in factor_ids:
                findings.append(
                    Finding(
                        "dangling-vault-factor",
                        strategy_id,
                        f"strategy {strategy_id!r} references missing factor_id {factor_id!r}",
                    )
                )
    return findings


def _check_book_refs(vault_root: Path) -> list[Finding]:
    strategy_ids = _string_set(
        vault.list_strategies(root=vault_root).get("strategy_id", pd.Series(dtype=object))
    )
    books = vault.list_books(root=vault_root)

    findings: list[Finding] = []
    for _, row in books.iterrows():
        book_id = _string_value(row.get("book_id")) or "<unknown-book>"
        for strategy_id in _string_list(row.get("strategy_ids")):
            if strategy_id not in strategy_ids:
                findings.append(
                    Finding(
                        "dangling-vault-strategy",
                        book_id,
                        f"book {book_id!r} references missing strategy_id {strategy_id!r}",
                    )
                )
    return findings


def _check_family_aliases(
    ledger: pd.DataFrame,
    *,
    alias_config: Path,
    known_alias_pairs: Iterable[tuple[str, str]],
) -> list[Finding]:
    families = _string_set(ledger.get("family", pd.Series(dtype=object)))
    registered = registered_alias_pairs(alias_config)

    findings: list[Finding] = []
    for left, right in known_alias_pairs:
        pair = frozenset((left, right))
        if left in families and right in families and pair not in registered:
            findings.append(
                Finding(
                    "unregistered-family-alias",
                    " ↔ ".join(sorted(pair)),
                    f"ledger contains both {left!r} and {right!r}, but {alias_config} does not register them as aliases",
                )
            )
    return findings


def _check_stacks(ledger: pd.DataFrame) -> list[Finding]:
    if ledger.empty or "stack" not in ledger.columns:
        return []

    legal = set(STACKS)
    findings: list[Finding] = []
    for _, row in ledger.iterrows():
        stack = _string_value(row.get("stack"))
        if stack and stack not in legal:
            exp_id = _string_value(row.get("exp_id")) or "<unknown-exp>"
            findings.append(
                Finding(
                    "illegal-stack",
                    exp_id,
                    f"ledger exp_id {exp_id!r} has stack {stack!r}; expected one of {tuple(STACKS)!r}",
                )
            )
    return findings


def _string_set(values: object) -> set[str]:
    if not isinstance(values, pd.Series):
        return set()
    return {item for item in (_string_value(v) for v in values) if item}


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, float) and pd.isna(value):
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, Iterable):
        return [item for item in (_string_value(v) for v in value) if item]
    item = _string_value(value)
    return [item] if item else []


def _string_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    if value is pd.NA:
        return ""
    text = str(value).strip()
    return "" if text in {"", "nan", "<NA>"} else text
