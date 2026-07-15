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
    OpenAICompatProposer,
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


class _ThrottledError(Exception):
    """Stands in for the openai SDK's RateLimitError (429) without importing it."""

    status_code = 429


# ------------------------------------------------- OpenAICompatProposer (free/cheap)
def _mock_oai(formula: str = "Corr(close, volume, 10)") -> MagicMock:
    client = MagicMock()
    msg = MagicMock()
    msg.content = f'{{"hypothesis": "volume confirms price", "formula": "{formula}"}}'
    client.chat.completions.create.return_value = MagicMock(choices=[MagicMock(message=msg)])
    return client


def test_openai_compat_proposer_returns_the_formula() -> None:
    p = OpenAICompatProposer(client=_mock_oai("Corr(close, volume, 10)"), model="x")
    assert p.propose(_request()) == "Corr(close, volume, 10)"


def test_openai_compat_proposer_sends_the_shared_system_prompt() -> None:
    """The DSL contract is the same whoever generates — one system prompt, not two."""
    client = _mock_oai()
    OpenAICompatProposer(client=client, model="x").propose(_request())
    messages = client.chat.completions.create.call_args.kwargs["messages"]
    assert messages[0]["role"] == "system"
    assert "OPERATORS" in messages[0]["content"]


def test_openai_compat_proposer_targets_the_weak_dimension_and_forbidden_motifs() -> None:
    client = _mock_oai()
    OpenAICompatProposer(client=client, model="x").propose(
        _request(dimension="stability", forbidden=frozenset({"Ma(close,t)"}))
    )
    user = str(client.chat.completions.create.call_args.kwargs["messages"][1])
    assert "stability" in user
    assert "Ma(close,t)" in user


def test_openai_compat_proposer_validates_through_the_same_dsl_allowlist() -> None:
    """A cheaper model hallucinates more, not less — the allowlist is why that's survivable."""
    p = OpenAICompatProposer(client=_mock_oai("__import__('os').system('rm -rf /')"), model="x")
    with pytest.raises(ValueError, match=r"unknown|refused|not a valid"):
        p.propose(_request())


def test_openai_compat_proposer_tolerates_a_model_that_wraps_json_in_prose() -> None:
    """Free models routinely ignore response_format and emit ```json fences."""
    client = _mock_oai()
    client.chat.completions.create.return_value.choices[
        0
    ].message.content = (
        'Sure! Here you go:\n```json\n{"hypothesis": "h", "formula": "Ma(close, 5)"}\n```'
    )
    assert OpenAICompatProposer(client=client, model="x").propose(_request()) == "Ma(close, 5)"


def test_openrouter_preset_resolves_base_url() -> None:
    from quant.alpha.jungle.proposer import PROVIDERS

    assert PROVIDERS["openrouter"].base_url == "https://openrouter.ai/api/v1"
    assert PROVIDERS["openrouter"].env_key == "OPENROUTER_API_KEY"


def test_openai_compat_proposer_retries_a_rate_limited_call() -> None:
    """Free tiers throttle constantly ('Provider returned error', 429). Without a retry a
    150-iteration search would burn most of its budget on transient throttling."""
    client = _mock_oai("Ma(close, 9)")
    good = client.chat.completions.create.return_value
    client.chat.completions.create.side_effect = [
        _ThrottledError("rate limited"),
        _ThrottledError("rate limited"),
        good,
    ]
    p = OpenAICompatProposer(client=client, model="x", max_retries=3, backoff=0.0)
    assert p.propose(_request()) == "Ma(close, 9)"
    assert client.chat.completions.create.call_count == 3


def test_openai_compat_proposer_gives_up_after_max_retries() -> None:
    client = _mock_oai()
    client.chat.completions.create.side_effect = _ThrottledError("rate limited")
    p = OpenAICompatProposer(client=client, model="x", max_retries=2, backoff=0.0)
    with pytest.raises(Exception, match=r"rate limited"):
        p.propose(_request())
    assert client.chat.completions.create.call_count == 2


def test_openai_compat_proposer_does_not_retry_a_bad_formula() -> None:
    """A model that emits garbage will emit garbage again — retrying wastes the quota.
    Only transport-level throttling is worth a retry."""
    client = _mock_oai("Frobnicate(close, 5)")
    p = OpenAICompatProposer(client=client, model="x", max_retries=3, backoff=0.0)
    with pytest.raises(ValueError, match=r"unknown operator|refused"):
        p.propose(_request())
    assert client.chat.completions.create.call_count == 1
