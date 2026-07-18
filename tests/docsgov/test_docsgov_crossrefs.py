"""docsgov.crossrefs — ledger/vault/insights 三库互指引用完整性硬闸 (qs-p5y).

Three constructed violations must each turn the gate red: a dangling vault id, an
unregistered family alias, and an illegal stack value. The core is a pure function
fed collected structures; collectors are exercised against a tmp_path fixture and
the real committed repo (which must stay clean).
"""

from __future__ import annotations

import json
from pathlib import Path

from quant.docsgov.crossrefs import (
    LedgerRefs,
    VaultRefs,
    check_crossrefs,
    collect_insight_families,
    collect_ledger,
    collect_vault,
)

_CFG = {"ideas": {"pages": {"high52w": None, "qlib_expr": None}}}


def _clean_vault() -> VaultRefs:
    return VaultRefs(
        factors=frozenset({"f1"}),
        strategies=frozenset({"s1"}),
        books=frozenset({"b1"}),
        strategy_factor_ids={"s1": ("f1",)},
        strategy_exp_ids={"s1": "exp1"},
        book_strategy_ids={"b1": ("s1",)},
        families={"factors/f1": "qlib_expr"},
    )


def _clean_ledger() -> LedgerRefs:
    return LedgerRefs(
        families=frozenset({"high52w"}),
        exp_ids=frozenset({"exp1"}),
        stacks=frozenset({("exp1", "alpha")}),
    )


class TestCrossrefsGate:
    def test_clean_fixture_passes(self) -> None:
        assert check_crossrefs(_CFG, ledger=_clean_ledger(), vault=_clean_vault()) == []

    def test_dangling_factor_id_fails(self) -> None:
        vault = _clean_vault()
        vault.strategy_factor_ids["s1"] = ("f1", "ghost_factor")
        findings = check_crossrefs(_CFG, ledger=_clean_ledger(), vault=vault)
        assert [f.kind for f in findings] == ["crossref-dangling-vault-id"]
        assert "ghost_factor" in findings[0].detail

    def test_dangling_book_strategy_id_fails(self) -> None:
        vault = _clean_vault()
        vault.book_strategy_ids["b1"] = ("ghost_strategy",)
        findings = check_crossrefs(_CFG, ledger=_clean_ledger(), vault=vault)
        assert [f.kind for f in findings] == ["crossref-dangling-vault-id"]
        assert findings[0].target == "books/b1"

    def test_dangling_exp_id_fails(self) -> None:
        vault = _clean_vault()
        vault.strategy_exp_ids["s1"] = "never_ran"
        findings = check_crossrefs(_CFG, ledger=_clean_ledger(), vault=vault)
        assert [f.kind for f in findings] == ["crossref-dangling-exp-id"]
        assert "never_ran" in findings[0].detail

    def test_unregistered_vault_family_fails(self) -> None:
        vault = _clean_vault()
        vault.families["factors/f1"] = "mvt_mom"  # alias never registered
        findings = check_crossrefs(_CFG, ledger=_clean_ledger(), vault=vault)
        assert [f.kind for f in findings] == ["crossref-family-unregistered"]
        assert "mvt_mom" in findings[0].detail

    def test_unregistered_insight_family_fails(self) -> None:
        findings = check_crossrefs(
            _CFG,
            ledger=_clean_ledger(),
            vault=_clean_vault(),
            insight_families=frozenset({"rogue_family"}),
        )
        assert [f.kind for f in findings] == ["crossref-family-unregistered"]
        assert findings[0].doc == "research/insights"

    def test_ledger_family_counts_as_registered(self) -> None:
        # a family present in the ledger needs no separate ideas.pages entry here
        vault = _clean_vault()
        vault.families["factors/f1"] = "high52w"
        assert check_crossrefs(_CFG, ledger=_clean_ledger(), vault=vault) == []

    def test_illegal_stack_value_fails(self) -> None:
        ledger = LedgerRefs(
            families=frozenset({"high52w"}),
            exp_ids=frozenset({"exp1"}),
            stacks=frozenset({("exp1", "layer")}),  # CONTEXT.md: avoid "layer"
        )
        findings = check_crossrefs(_CFG, ledger=ledger, vault=_clean_vault())
        assert [f.kind for f in findings] == ["crossref-illegal-stack"]
        assert "'layer'" in findings[0].detail


class TestCollectors:
    def test_collect_vault_and_insights(self, tmp_path: Path) -> None:
        vd = tmp_path / "vault"
        for kind, vid, meta in [
            ("factors", "f1", {"factor_id": "f1", "family": "qlib_expr"}),
            ("strategies", "s1", {"strategy_id": "s1", "factor_ids": ["f1"], "exp_id": "exp1"}),
            ("books", "b1", {"book_id": "b1", "strategy_ids": ["s1"]}),
        ]:
            d = vd / kind / vid
            d.mkdir(parents=True)
            (d / "meta.json").write_text(json.dumps(meta))
        (vd / "factors/broken").mkdir()
        (vd / "factors/broken/meta.json").write_text("{not json")  # tolerated, skipped

        vault = collect_vault(vd)
        assert vault.factors == frozenset({"f1"})
        assert vault.strategy_factor_ids == {"s1": ("f1",)}
        assert vault.strategy_exp_ids == {"s1": "exp1"}
        assert vault.book_strategy_ids == {"b1": ("s1",)}
        assert vault.families == {"factors/f1": "qlib_expr"}

        ins = tmp_path / "insights"
        ins.mkdir()
        (ins / "2026-07-17.json").write_text(
            json.dumps([{"title": "x", "family": "high52w"}, {"title": "y"}])
        )
        assert collect_insight_families(ins) == frozenset({"high52w"})

    def test_collect_ledger_drops_null_stacks(self, tmp_path: Path) -> None:
        import pandas as pd

        pd.DataFrame(
            {"exp_id": ["e1", "e2"], "family": ["high52w", "high52w"], "stack": ["alpha", None]}
        ).to_parquet(tmp_path / "a.parquet")
        pd.DataFrame({"exp_id": ["e3"], "family": ["other"]}).to_parquet(  # no stack column
            tmp_path / "b.parquet"
        )
        ledger = collect_ledger(tmp_path)
        assert ledger.families == frozenset({"high52w", "other"})
        assert ledger.exp_ids == frozenset({"e1", "e2", "e3"})
        assert ledger.stacks == frozenset({("e1", "alpha")})


def test_committed_repo_is_clean() -> None:
    # The real ledger/vault/insights must pass the gate — this is what `docsgov all`
    # enforces in CI; failing here means a dangling pointer landed on main.
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "config/docsgov.json").read_text())
    findings = check_crossrefs(
        cfg,
        ledger=collect_ledger(root / "research/ledger"),
        vault=collect_vault(root / "research/vault"),
        insight_families=collect_insight_families(root / "research/insights"),
    )
    assert findings == []
