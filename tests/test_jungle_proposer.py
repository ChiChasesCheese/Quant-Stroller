"""Spec for the Proposer seam (quant.alpha.jungle.proposer).

This is the module the paper spends its money on — and therefore the one that must not be
required to run a test. :class:`Proposer` is a protocol, so the whole MCTS loop can be driven
by a deterministic :class:`MutationProposer` offline (zero network, zero API cost) and by
:class:`ClaudeProposer` in production.

The ClaudeProposer tests use a mocked client (repo convention: tests never hit the network).
They pin the things that are expensive or fatal to get wrong at runtime: no ``temperature``
(a 400 on Opus 4.8), a cached system prefix (the cost lever across thousands of calls), and
the paper's two-step generate (hypothesis then formula).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from quant.alpha.jungle.dsl import evaluate
from quant.alpha.jungle.fsa import violates
from quant.alpha.jungle.proposer import (
    ClaudeProposer,
    MutationProposer,
    RefineRequest,
)
from quant.alpha.jungle.score import AlphaScore

_SCORE = AlphaScore(
    effectiveness=0.4, diversity=0.9, turnover=0.8, stability=0.5, overfitting_risk=0.6
)


def _request(formula: str = "Ma(close, 5)", **kw) -> RefineRequest:
    base = {
        "formula": formula,
        "score": _SCORE,
        "dimension": "effectiveness",
        "zoo_examples": ["Std(close - vwap, 25) / Std(vwap, 40)"],
        "forbidden": frozenset(),
    }
    base.update(kw)
    return RefineRequest(**base)  # type: ignore[arg-type]


def _panels():
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    idx = pd.date_range("2020-01-01", periods=60, freq="B", tz="UTC")
    cols = ["A", "B", "C"]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (60, 3)), axis=0), index=idx, columns=cols
    )
    return {
        "open": close.shift(1).bfill(),
        "high": close + 1,
        "low": close - 1,
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (60, 3)), index=idx, columns=cols),
    }


# --------------------------------------------------------------- MutationProposer
def test_offline_proposer_returns_an_evaluable_formula() -> None:
    """The offline proposer is only useful if what it emits actually runs."""
    out = MutationProposer(seed=0).propose(_request())
    assert isinstance(evaluate(out, _panels()).shape, tuple)


def test_offline_proposer_is_deterministic_for_a_seed() -> None:
    """The whole point of the seam: a reproducible search with no API in the loop."""
    a = MutationProposer(seed=7).propose(_request())
    b = MutationProposer(seed=7).propose(_request())
    assert a == b


def test_offline_proposer_varies_with_the_seed() -> None:
    proposals = {MutationProposer(seed=s).propose(_request()) for s in range(12)}
    assert len(proposals) > 1


def test_offline_proposer_mutates_rather_than_echoing_the_parent() -> None:
    out = MutationProposer(seed=3).propose(_request("Ma(close, 5)"))
    assert out != "Ma(close, 5)"


def test_offline_proposer_seeds_a_formula_when_there_is_no_parent() -> None:
    out = MutationProposer(seed=1).propose(_request(formula=""))
    assert out
    assert isinstance(evaluate(out, _panels()).shape, tuple)


def test_offline_proposer_respects_forbidden_subtrees() -> None:
    """FSA is only real if the generator actually honours it."""
    forbidden = frozenset({"Ma(close,t)"})
    for seed in range(20):
        out = MutationProposer(seed=seed).propose(_request("Ma(close, 5)", forbidden=forbidden))
        assert not violates(out, forbidden), f"seed {seed} emitted forbidden motif: {out}"


# ----------------------------------------------------------------- ClaudeProposer
def _mock_client(formula: str = "Std(Pct(close, 10), 20)") -> MagicMock:
    client = MagicMock()
    block = MagicMock()
    block.type = "text"
    block.text = f'{{"hypothesis": "vol of returns predicts reversal", "formula": "{formula}"}}'
    client.messages.create.return_value = MagicMock(content=[block])
    return client


def test_claude_proposer_returns_the_formula_from_the_response() -> None:
    p = ClaudeProposer(client=_mock_client("Std(Pct(close, 10), 20)"))
    assert p.propose(_request()) == "Std(Pct(close, 10), 20)"


def test_claude_proposer_never_sends_temperature() -> None:
    """`temperature` is REMOVED on Opus 4.8 — sending it is a 400, not a warning."""
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request())
    kwargs = client.messages.create.call_args.kwargs
    assert "temperature" not in kwargs
    assert "top_p" not in kwargs
    assert "top_k" not in kwargs


def test_claude_proposer_caches_the_stable_system_prefix() -> None:
    """The system prompt is identical across thousands of proposals; caching it is the
    difference between the paper's $74 GPT-4.1 run and a cheap one."""
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request())
    system = client.messages.create.call_args.kwargs["system"]
    assert any(b.get("cache_control") for b in system)


def test_claude_proposer_asks_for_structured_output() -> None:
    """The paper's two-step (hypothesis -> formula) as one schema-constrained call."""
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request())
    fmt = client.messages.create.call_args.kwargs["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert set(fmt["schema"]["required"]) == {"hypothesis", "formula"}


def test_claude_proposer_tells_the_model_which_dimension_to_fix() -> None:
    """Paper eq. 4: the refinement is targeted at the selected weak dimension i*."""
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request(dimension="turnover"))
    prompt = str(client.messages.create.call_args.kwargs["messages"])
    assert "turnover" in prompt


def test_claude_proposer_passes_forbidden_motifs_into_the_prompt() -> None:
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request(forbidden=frozenset({"Pct(close,t)"})))
    prompt = str(client.messages.create.call_args.kwargs["messages"])
    assert "Pct(close,t)" in prompt


def test_claude_proposer_rejects_a_formula_the_dsl_cannot_evaluate() -> None:
    """An LLM emitting `import os` or a bogus operator must not reach the evaluator."""
    p = ClaudeProposer(client=_mock_client("Frobnicate(close, 5)"))
    with pytest.raises(ValueError, match=r"unknown operator|refused"):
        p.propose(_request())


def test_claude_proposer_uses_opus_by_default() -> None:
    client = _mock_client()
    ClaudeProposer(client=client).propose(_request())
    assert client.messages.create.call_args.kwargs["model"] == "claude-opus-4-8"
