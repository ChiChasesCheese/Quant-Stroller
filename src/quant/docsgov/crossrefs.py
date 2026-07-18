"""crossrefs — ledger/vault/insights 三库互指引用完整性硬闸.

docsgov 的 refs/ideas 闸管 docs↔code;这一层管**研究三库之间的指针**:

- vault ``StrategyMeta.factor_ids`` / ``BookMeta.strategy_ids`` 指向的 vault 条目必须存在,
  ``StrategyMeta.exp_id`` 必须能在 ledger 里找到 —— 悬空 id 即红;
- vault meta / insights 里出现的 ``family`` 必须已登记(``ideas.pages`` 注册表加上
  ledger 存量 family)—— 未登记别名即红(别名收敛本身归 qs-dgj,这里只挡新增漂移);
- ledger ``stack`` 列只准 ``alpha|overlay|book``(缺失/None 属 legacy,由
  ``infer_stack`` 回填,不在此闸范围)。

核心逻辑纯函数(吃三个 collect 出来的结构);pandas 只在 :func:`collect_ledger`
惰性 import,模块其余部分 stdlib-only、零 quant.*(docsgov 之外)耦合。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding

# Deliberate duplicate of quant.experiment.ledger.STACKS: docsgov modules must not
# import quant.* outside quant.docsgov (AST-enforced in tests/docsgov).
LEGAL_STACKS: tuple[str, ...] = ("alpha", "overlay", "book")


@dataclass(frozen=True)
class LedgerRefs:
    """What the crossref gate needs from ``research/ledger``."""

    families: frozenset[str] = frozenset()
    exp_ids: frozenset[str] = frozenset()
    stacks: frozenset[tuple[str, str]] = frozenset()  # (exp_id, stack), nulls dropped


@dataclass(frozen=True)
class VaultRefs:
    """What the crossref gate needs from ``research/vault``."""

    factors: frozenset[str] = frozenset()
    strategies: frozenset[str] = frozenset()
    books: frozenset[str] = frozenset()
    strategy_factor_ids: dict[str, tuple[str, ...]] = field(default_factory=dict)
    strategy_exp_ids: dict[str, str] = field(default_factory=dict)
    book_strategy_ids: dict[str, tuple[str, ...]] = field(default_factory=dict)
    families: dict[str, str] = field(default_factory=dict)  # "<kind>/<id>" -> family


def collect_ledger(ledger_dir: Path) -> LedgerRefs:
    """Families, exp_ids and non-null (exp_id, stack) pairs from ledger parquet."""
    import pandas as pd  # lazy: the module's single third-party touchpoint, CLI-only

    families: set[str] = set()
    exp_ids: set[str] = set()
    stacks: set[tuple[str, str]] = set()
    for p in sorted(ledger_dir.glob("*.parquet")):
        try:
            df = pd.read_parquet(p)
        except Exception:
            continue  # schema-tolerant, same stance as ideas.collect_families
        if "family" in df.columns:
            families.update(str(f) for f in df["family"].dropna().unique())
        if "exp_id" in df.columns:
            exp_ids.update(str(e) for e in df["exp_id"].dropna().unique())
            if "stack" in df.columns:
                pairs = df[["exp_id", "stack"]].dropna().drop_duplicates()
                stacks.update((str(e), str(s)) for e, s in pairs.itertuples(index=False))
    return LedgerRefs(frozenset(families), frozenset(exp_ids), frozenset(stacks))


def _metas(kind_dir: Path) -> dict[str, dict[str, Any]]:
    metas: dict[str, dict[str, Any]] = {}
    for meta_p in sorted(kind_dir.glob("*/meta.json")):
        try:
            metas[meta_p.parent.name] = json.loads(meta_p.read_text())
        except Exception:
            continue  # unreadable meta is vault's own write-path problem, not this gate's
    return metas


def collect_vault(vault_dir: Path) -> VaultRefs:
    """Ids, cross-pointers and family tags from ``research/vault/*/*/meta.json``."""
    factors = _metas(vault_dir / "factors")
    strategies = _metas(vault_dir / "strategies")
    books = _metas(vault_dir / "books")

    families: dict[str, str] = {}
    for kind, metas in (("factors", factors), ("strategies", strategies), ("books", books)):
        for vid, meta in metas.items():
            fam = meta.get("family")
            if fam:
                families[f"{kind}/{vid}"] = str(fam)

    return VaultRefs(
        factors=frozenset(factors),
        strategies=frozenset(strategies),
        books=frozenset(books),
        strategy_factor_ids={
            sid: tuple(str(f) for f in meta.get("factor_ids") or ())
            for sid, meta in strategies.items()
        },
        strategy_exp_ids={
            sid: str(meta["exp_id"]) for sid, meta in strategies.items() if meta.get("exp_id")
        },
        book_strategy_ids={
            bid: tuple(str(s) for s in meta.get("strategy_ids") or ())
            for bid, meta in books.items()
        },
        families=families,
    )


def collect_insight_families(insights_dir: Path) -> frozenset[str]:
    """Optional ``family`` tags on curated insights (forward hook; absent today)."""
    families: set[str] = set()
    for p in sorted(insights_dir.glob("*.json")):
        try:
            items = json.loads(p.read_text())
        except Exception:
            continue
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("family"):
                families.add(str(item["family"]))
    return frozenset(families)


def check_crossrefs(
    config: dict[str, Any],
    *,
    ledger: LedgerRefs,
    vault: VaultRefs,
    insight_families: frozenset[str] = frozenset(),
) -> list[Finding]:
    """Pure core: every cross-library pointer must resolve, every family be registered."""
    findings: list[Finding] = []

    for sid in sorted(vault.strategy_factor_ids):
        for fid in vault.strategy_factor_ids[sid]:
            if fid not in vault.factors:
                findings.append(
                    Finding(
                        "research/vault",
                        "crossref-dangling-vault-id",
                        f"strategies/{sid}",
                        f"factor_ids entry {fid!r} has no research/vault/factors/{fid}/ — "
                        "save the factor first or fix the pointer",
                    )
                )
    for bid in sorted(vault.book_strategy_ids):
        for sid in vault.book_strategy_ids[bid]:
            if sid not in vault.strategies:
                findings.append(
                    Finding(
                        "research/vault",
                        "crossref-dangling-vault-id",
                        f"books/{bid}",
                        f"strategy_ids entry {sid!r} has no research/vault/strategies/{sid}/ — "
                        "save the strategy first or fix the pointer",
                    )
                )
    for sid in sorted(vault.strategy_exp_ids):
        exp_id = vault.strategy_exp_ids[sid]
        if exp_id not in ledger.exp_ids:
            findings.append(
                Finding(
                    "research/vault",
                    "crossref-dangling-exp-id",
                    f"strategies/{sid}",
                    f"exp_id {exp_id!r} not found in research/ledger — the vault entry "
                    "claims provenance the ledger cannot back",
                )
            )

    registry = set(config.get("ideas", {}).get("pages", {})) | ledger.families
    for ref, fam in sorted(vault.families.items()):
        if fam not in registry:
            findings.append(
                Finding(
                    "research/vault",
                    "crossref-family-unregistered",
                    ref,
                    f"family {fam!r} is neither a ledger family nor registered under "
                    "ideas.pages in config/docsgov.json — one direction one family "
                    "(register it, or map to null for a deliberate grandfather)",
                )
            )
    for fam in sorted(insight_families - registry):
        findings.append(
            Finding(
                "research/insights",
                "crossref-family-unregistered",
                fam,
                f"insight tagged with family {fam!r} which is neither a ledger family "
                "nor registered under ideas.pages in config/docsgov.json",
            )
        )

    for exp_id, stack in sorted(ledger.stacks):
        if stack not in LEGAL_STACKS:
            findings.append(
                Finding(
                    "research/ledger",
                    "crossref-illegal-stack",
                    exp_id,
                    f"stack {stack!r} is not one of {'|'.join(LEGAL_STACKS)} — "
                    "see CONTEXT.md 策略栈 terminology",
                )
            )

    return findings
