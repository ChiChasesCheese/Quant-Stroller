"""Spec for the deterministic scout triage rubric (G2.3 / qs-1yp.5).

Rubric is the testable judgment core: bd dedup / scoreboard saturation / small-capacity thesis /
formula_space archiving / tool-repo rejection. Zero network; all context injected.
"""

from __future__ import annotations

from quant.scout.rubric import RubricContext, score_idea


def _idea(
    *,
    idea_id: str = "abc123",
    source: str = "arxiv",
    title: str = "Intraday order-flow imbalance alpha",
    summary: str = "We study microcap capacity for a propshop book.",
    bucket: str = "capacity_niche",
    url: str = "https://arxiv.org/abs/2601.00001",
) -> dict[str, object]:
    return {
        "idea_id": idea_id,
        "source": source,
        "title": title,
        "summary": summary,
        "bucket": bucket,
        "url": url,
    }


def test_formula_space_is_rejected_as_archive() -> None:
    score = score_idea(
        _idea(bucket="formula_space", title="Yet another factor transform"),
        ctx=RubricContext(),
    )
    assert score.decision == "reject"
    assert score.checks["formula_archive"] is True
    assert "公式" in score.rationale or "formula" in score.rationale.lower()


def test_bd_title_dup_rejects() -> None:
    score = score_idea(
        _idea(title="Test intraday OFI alpha on US"),
        ctx=RubricContext(open_ticket_titles=frozenset({"Test intraday OFI alpha on US"})),
    )
    assert score.decision == "reject"
    assert score.checks["bd_dup"] is True
    assert "同名票" in score.rationale or "去重" in score.rationale


def test_crowded_keyword_rejects_as_saturated() -> None:
    score = score_idea(
        _idea(
            title="Classic pairs trading mean reversion",
            summary="stat arb pairs on SPY/QQQ",
            bucket="capacity_niche",
        ),
        ctx=RubricContext(saturated_families=frozenset({"pairs"})),
    )
    assert score.decision == "reject"
    assert score.checks["saturated"] is True


def test_capacity_niche_accepts_with_priority_and_module() -> None:
    score = score_idea(
        _idea(bucket="capacity_niche", title="Microcap illiquidity niche sleeve"),
        ctx=RubricContext(),
    )
    assert score.decision == "accept"
    assert score.priority == 1
    assert score.module == "strategy-research"
    assert score.checks["small_capital"] is True
    assert score.title  # non-empty ticket title


def test_data_axis_maps_to_data_module() -> None:
    score = score_idea(
        _idea(
            bucket="data_axis",
            title="PIT earnings call transcript panel",
            summary="new alternative data axis for PEAD",
        ),
        ctx=RubricContext(),
    )
    assert score.decision == "accept"
    assert score.module == "data"
    assert score.priority == 1


def test_github_tooling_without_alpha_rejects() -> None:
    score = score_idea(
        _idea(
            source="github",
            title="acme/awesome-quant-sdk",
            summary="A trading framework / SDK wrapper dashboard",
            bucket="formula_space",
        ),
        ctx=RubricContext(),
    )
    assert score.decision == "reject"
    assert score.checks["tooling"] is True or score.checks["formula_archive"] is True
