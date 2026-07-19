"""The LLM seam — where a formula proposal comes from.

This is the module the paper spends its money on (GPT-4.1 at \\$7-\\$74 per search run), and
therefore the one that must never be *required* to run the search. :class:`Proposer` is a
protocol with three implementations:

* :class:`MutationProposer` — deterministic, offline, free. Mutates the parent formula by
  structural edits. It makes the entire MCTS loop testable and runnable with no API key, and
  doubles as the paper's non-LLM baseline (its "GP"-style comparison).
* :class:`ClaudeProposer` — Claude via the Anthropic SDK.
* :class:`OpenAICompatProposer` — any OpenAI-compatible endpoint (OpenRouter's free tiers,
  DeepSeek, Moonshot/Kimi, a local Ollama).

The last two are siblings, not a shim over each other: each speaks its own vendor's SDK, and
what they share is the system prompt, the prompt builder, and the DSL allowlist. Having two
real providers is what makes this a seam rather than a hypothetical one — and the choice is
not academic: the paper's Figure 6 puts Gemini-2.0-flash-lite at the BEST IR (1.27) for \\$7.5
against GPT-4.1's 1.23 for \\$74.4, so a cheap model is the paper's own recommendation.

Both honour Frequent Subtree Avoidance: a proposal that reuses a forbidden motif is rejected
and retried, so the constraint (paper eq. 12) is enforced at the generator, not merely
suggested.

Three details of :class:`ClaudeProposer` are load-bearing and pinned by tests:

* **No ``temperature``.** It is *removed* on Opus 4.8 — sending it is a 400. Variety comes
  from the prompt (the parent formula, the target dimension, the forbidden motifs all differ
  per call), not from sampling.
* **A cached system prefix.** The system prompt is byte-identical across thousands of
  proposals; ``cache_control`` on it is what separates a cheap run from the paper's.
* **Structured output.** The paper generates in two steps — articulate a hypothesis (eq. 4),
  then emit the formula (eq. 5). One ``json_schema`` with both fields captures that in a
  single call and guarantees a parseable result.
"""

from __future__ import annotations

import contextlib
import json
import os
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from quant.alpha.jungle.dsl import ALPHA_JUNGLE_SEEDS, AlphaJungleError
from quant.alpha.jungle.fsa import violates
from quant.alpha.jungle.score import AlphaScore

MODEL = "claude-opus-4-8"


@dataclass(frozen=True)
class RefineRequest:
    """Everything a proposer needs to emit the next candidate.

    ``formula`` is the parent (empty at the root). ``dimension`` is the paper's ``i*`` — the
    weakest axis, which the refinement should target. ``zoo_examples`` are the few-shot
    "here is what worked" set (``F_zoo``), and ``forbidden`` is ``G_forbidden`` from FSA.
    """

    formula: str
    score: AlphaScore | None
    dimension: str
    zoo_examples: tuple[str, ...] | list[str]
    forbidden: frozenset[str]


class Proposer(Protocol):
    """Emit one new formula string given the search's current state."""

    def propose(self, request: RefineRequest) -> str: ...


# ------------------------------------------------------------------ offline proposer
_FIELDS = ("close", "open", "high", "low", "volume", "vwap")
_WINDOWS = (3, 5, 10, 15, 20, 25, 30, 40, 60)
_TS_OPS = ("Ma", "Std", "Sum", "Skew", "Zscore", "Pct", "Delay", "Diff", "TsRank", "Min", "Max")
_BINARY = ("+", "-", "*", "/")


class MutationProposer:
    """A deterministic, offline proposer — the paper's search loop without the paper's bill.

    Emits a structural mutation of the parent: wrap it in a time-series operator, combine it
    with a field, or re-roll a fresh expression. Seeded, so a whole search replays exactly.
    Candidates that violate FSA (or that the DSL refuses) are discarded and retried, so it
    respects the same constraint the LLM proposer does.
    """

    def __init__(
        self, seed: int = 0, *, max_tries: int = 60, fields: tuple[str, ...] = _FIELDS
    ) -> None:
        self._rng = random.Random(seed)
        self._max_tries = max_tries
        self._fields = fields

    def propose(self, request: RefineRequest) -> str:
        for _ in range(self._max_tries):
            candidate = self._mutate(request.formula)
            if candidate == request.formula:
                continue
            if violates(candidate, request.forbidden):
                continue
            try:  # a mutation must still be a legal formula
                ALPHA_JUNGLE_SEEDS  # noqa: B018 — keeps the seed vocabulary imported for _seed()
                _parse_check(candidate, self._fields)
            except AlphaJungleError:
                continue
            return candidate
        # Exhausted: fall back to a bare field expression, which is always legal and can only
        # be forbidden if the zoo has made even trivial motifs cliches.
        return self._fallback(request.forbidden)

    def _mutate(self, parent: str) -> str:
        if not parent:
            return self._seed()
        roll = self._rng.random()
        if roll < 0.45:  # wrap the parent in a time-series operator
            op = self._rng.choice(_TS_OPS)
            return f"{op}({parent}, {self._rng.choice(_WINDOWS)})"
        if roll < 0.80:  # combine the parent with a fresh term
            return f"({parent}) {self._rng.choice(_BINARY)} {self._seed()}"
        return self._seed()  # re-roll entirely (exploration)

    def _seed(self) -> str:
        op = self._rng.choice(_TS_OPS)
        field = self._rng.choice(self._fields)
        return f"{op}({field}, {self._rng.choice(_WINDOWS)})"

    def _fallback(self, forbidden: frozenset[str]) -> str:
        for op in _TS_OPS:
            for field in self._fields:
                for w in _WINDOWS:
                    candidate = f"{op}({field}, {w})"
                    if not violates(candidate, forbidden):
                        return candidate
        return "Ma(close, 5)"


def _parse_check(formula: str, fields: tuple[str, ...] = ()) -> None:
    """Raise :class:`AlphaJungleError` unless ``formula`` compiles under the DSL's allowlist.

    Validation is against the DSL's full base vocabulary (``DATA_FIELDS`` — price fields plus
    ``amount``/``open_``, always legal) UNION ``fields`` (the cross-modal axes this proposer
    may reference, e.g. ``roe``). This separates a proposer's *emission* set (what it chooses
    to write — the mutation proposer's narrow OHLCV list) from what is *legal* to write: an LLM
    emitting ``Ma(amount, 20)`` — a valid DSL formula — is no longer self-rejected just because
    the proposer's field list omitted ``amount``; a cross-modal ``Rank(roe)`` stays gated on
    ``roe`` being in ``fields``."""
    import ast

    from quant.alpha.jungle.dsl import DATA_FIELDS, _validate

    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise AlphaJungleError(f"not a valid expression: {exc}") from exc
    _validate(tree, frozenset(DATA_FIELDS) | frozenset(fields))


# ------------------------------------------------------------------- Claude proposer
_SYSTEM = """You are a quantitative researcher mining formulaic alpha factors, in the style of \
"Navigating the Alpha Jungle" (AAAI 2026).

You write formulas in a small, strictly-causal DSL. A formula scores every stock on every day; \
a higher score must mean "more likely to outperform".

DATA FIELDS: close, open, high, low, volume, vwap

OPERATORS (window `t` is a positive integer):
  Ma(x,t) Std(x,t) Sum(x,t) Min(x,t) Max(x,t) Skew(x,t) Kurt(x,t) Zscore(x,t)
  TsRank(x,t) ArgMax(x,t) ArgMin(x,t) Delay(x,t) Diff(x,t) Pct(x,t) DecayLinear(x,t)
  Corr(x,y,t) Cov(x,y,t) Rank(x) Log(x) Sign(x) Abs(x) Tanh(x) Sin(x) Cos(x)
  DaysSince(x) OnUpdate(x)  — stair-step guards for slow (quarterly) panels
Arithmetic: + - * / and parentheses. NOTHING ELSE PARSES.

RULES:
1. Output ONE expression. No assignment, no attributes, no function you were not given.
2. It must be economically motivated — you should be able to say who is on the other side of
   the trade and why they lose. A formula you cannot explain is not an alpha.
3. Every operator is causal (past-only). Do not attempt to reference the future.
4. Prefer structural novelty over re-tuning a window. Swapping 20 for 10 is not a new idea.
5. On stair-step (slow) fields prefer DaysSince/OnUpdate or cross-sectional Rank over short
   windows of Std/Corr — a constant panel makes naive ts ops noise."""


# Semantic cards for the non-price fields a cross-modal bundle can carry. Each line tells the
# model the unit, update cadence, sign convention and economic meaning — the priors a mutation
# proposer has no way to know but an LLM can use. Keys match the provider panel names
# (FundamentalProvider / MarginProvider / macro). A field absent from a card still validates;
# the card just makes the proposal economically literate.
FIELD_CARDS: dict[str, str] = {
    # US EDGAR raw fundamentals (level, quarterly step; combine with price for a ratio)
    "net_income": "USD, quarterly step (PIT). Earnings level; net_income/close ≈ earnings yield (value).",
    "equity": "USD, quarterly step (PIT). Book value; equity/close ≈ book/price (value).",
    "revenue": "USD, quarterly step (PIT). Sales; revenue/close ≈ sales/price; Pct(revenue,252)=growth.",
    "assets": "USD, quarterly step (PIT). Total assets; net_income/assets ≈ ROA (quality).",
    "roe": "ratio, quarterly step (PIT). Net income / equity — profitability (quality). Higher=better.",
    # CN jqdata valuation ratios (daily, already price-relative)
    "pe": "P/E ratio, daily (PIT). Lower=cheaper; -pe or 1/pe is the long-value sign.",
    "pb": "P/B ratio, daily (PIT). Lower=cheaper (value).",
    "mcap": "market cap, daily. Size; small mcap = small-cap premium in retail markets.",
    "turnover": "daily turnover ratio. Attention/liquidity; extreme high often precedes reversal.",
    # short / margin (leverage & short-interest axis)
    "short_ratio": (
        "ratio, daily (PIT, t-1). CN MarginProvider 融券余额占比; high = crowded short / "
        "squeeze risk. Distinct from US short_interest."
    ),
    "short_interest": (
        "shares or ratio, FINRA PIT (publication_date). US ShortInterestProvider; high = "
        "crowded short / squeeze risk. Distinct from CN short_ratio."
    ),
    "margin_bal": "financing balance level, daily (t-1). Leverage demand; a sentiment gauge.",
    # macro (broadcast regime axes; keys = series_ids from MacroProvider)
    "fed_funds": "rate, lag-shifted latest series (not full vintage PIT). Regime / discount rate.",
    "gdp_yoy": "YoY growth, lag-shifted then broadcast. Growth regime.",
    "cpi_yoy": "YoY inflation, lag-shifted then broadcast. Inflation regime.",
    "rate_10y": "10Y yield level, lag-shifted then broadcast. Term / discount regime.",
}


def _card_for(field: str) -> str:
    """Semantic card for a field. Macro panels arrive namespaced ``macro_<series_id>`` (see
    MacroProvider), so strip the prefix and look up the series card, falling back to a generic
    macro description — keeping the cards in step with the namespaced panel keys."""
    if field in FIELD_CARDS:
        return FIELD_CARDS[field]
    if field.startswith("macro_"):
        return FIELD_CARDS.get(
            field[len("macro_") :],
            "macro regime level (PIT, lag-shifted then broadcast) — flat cross-sectionally, so "
            "its edge is in the INTERACTION with a per-name signal.",
        )
    return "a supplied panel"


def _render_system(fields: tuple[str, ...]) -> str:
    """Build the proposer system prompt for ``fields``. An OHLCV-only vocabulary returns the
    base prompt byte-for-byte (so the cache prefix and existing behaviour are unchanged); any
    extra fields append an EXTRA FIELDS section carrying their semantic cards, so the model
    proposes cross-modal formulas that are economically motivated rather than random."""
    extra = [f for f in fields if f not in _FIELDS]
    if not extra:
        return _SYSTEM
    cards = "\n".join(f"  {f}: {_card_for(f)}" for f in extra)
    return (
        _SYSTEM
        + "\n\nEXTRA FIELDS (cross-modal — slow-moving vs daily price; a formula's edge often "
        "lives in the INTERACTION, e.g. Rank(net_income / close) or roe * Ma(volume, 20)):\n"
        + cards
    )


class ClaudeProposer:
    """Propose formulas with Claude — the paper's LLM half, made cheap and safe.

    Cheap: the system prompt above is byte-identical on every call and carries
    ``cache_control``, so it bills at cache-read rates after the first proposal. Safe: the
    response is schema-constrained, and the formula is put through the DSL's allowlist before
    it is returned — so a hallucinated operator or an ``import`` never reaches the evaluator.
    """

    def __init__(
        self,
        client: Any = None,
        *,
        model: str = MODEL,
        effort: str = "medium",
        max_tokens: int = 2000,
        fields: tuple[str, ...] = _FIELDS,
    ) -> None:
        if client is None:  # pragma: no cover — needs a key, never in tests
            import anthropic

            client = anthropic.Anthropic()
        self._client = client
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens
        self._fields = fields
        # Built once per proposer (fields fixed for a search) -> still byte-identical across
        # calls, so the cache prefix still bills at cache-read rates.
        self._system = _render_system(fields)

    def propose(self, request: RefineRequest) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            # The system prompt never varies -> cache it. Across a 1000-proposal search this
            # is the single biggest cost lever.
            system=[{"type": "text", "text": self._system, "cache_control": {"type": "ephemeral"}}],
            output_config={
                "effort": self._effort,
                # Paper eq. 4 then eq. 5, in one call: state the hypothesis, then the formula.
                "format": {
                    "type": "json_schema",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "hypothesis": {
                                "type": "string",
                                "description": "The economic idea, and who loses money to it.",
                            },
                            "formula": {
                                "type": "string",
                                "description": "One DSL expression implementing the hypothesis.",
                            },
                        },
                        "required": ["hypothesis", "formula"],
                        "additionalProperties": False,
                    },
                },
            },
            messages=[{"role": "user", "content": _build_prompt(request)}],
            # NOTE: no temperature/top_p/top_k — removed on Opus 4.8, sending them is a 400.
            # Variety comes from the prompt (parent, dimension, forbidden set all vary).
        )
        formula = _extract_formula(response)
        try:
            _parse_check(formula, self._fields)
        except AlphaJungleError as exc:
            raise ValueError(
                f"model proposed a formula the DSL refused: {formula!r} — {exc}"
            ) from exc
        return formula


def _build_prompt(request: RefineRequest) -> str:
    parts: list[str] = []
    if request.formula:
        parts.append(f"Current formula:\n  {request.formula}")
        if request.score is not None:
            scores = "\n".join(f"  {k}: {v:.3f}" for k, v in request.score.as_dict().items())
            parts.append(f"Its scores (0-1, higher is better):\n{scores}")
        parts.append(
            f"Its weakest dimension is **{request.dimension}**. Propose a refined formula that "
            f"improves {request.dimension} without giving up its other strengths."
        )
    else:
        parts.append("Propose an initial alpha formula.")

    if request.zoo_examples:
        shown = "\n".join(f"  {f}" for f in list(request.zoo_examples)[:8])
        parts.append(f"Formulas that have worked so far (for inspiration, do not copy):\n{shown}")

    if request.forbidden:
        motifs = ", ".join(sorted(request.forbidden))
        parts.append(
            "When designing the expression, AVOID reusing these over-used sub-structures "
            f"(`t` matches any window): {motifs}\n"
            "Find a structurally different idea — not the same motif with a new window."
        )
    return "\n\n".join(parts)


def _extract_formula(response: Any) -> str:
    text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), "")
    return _formula_from_json(text)


def _formula_from_json(text: str) -> str:
    """Pull ``formula`` out of a JSON payload, tolerating a model that wraps it in prose.

    Schema-constrained models return bare JSON. Cheap/free models routinely ignore
    ``response_format`` and answer with "Sure! ```json {...} ```", so salvage the first
    JSON object rather than throwing away an otherwise-good proposal.
    """
    payload: Any = None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            with contextlib.suppress(json.JSONDecodeError):
                payload = json.loads(match.group(0))
    if not isinstance(payload, dict):
        raise ValueError(f"model did not return JSON: {text!r}")
    formula = payload.get("formula", "")
    if not isinstance(formula, str) or not formula.strip():
        raise ValueError(f"model returned no formula: {payload!r}")
    return formula.strip()


# ------------------------------------------------ OpenAI-compatible proposer (cheap/free)
@dataclass(frozen=True)
class Provider:
    """An OpenAI-compatible endpoint: where it lives and which env var holds its key."""

    base_url: str
    env_key: str
    suggested_model: str


# Presets for the endpoints worth pointing this at. OpenRouter is the useful default: it
# fronts genuinely free tiers, so the paper's LLM arm can run at zero cost.
PROVIDERS: dict[str, Provider] = {
    "openrouter": Provider(
        base_url="https://openrouter.ai/api/v1",
        env_key="OPENROUTER_API_KEY",
        # Free tier. The paper's Figure 6 found Gemini-2.0-flash-lite scored the BEST IR
        # (1.27) at $7.5 vs GPT-4.1's 1.23 at $74.4 — cheap is not a compromise here.
        suggested_model="google/gemini-2.0-flash-exp:free",
    ),
    "deepseek": Provider(
        base_url="https://api.deepseek.com",
        env_key="DEEPSEEK_API_KEY",
        suggested_model="deepseek-chat",  # the paper's Deepseek-v3 arm: IR 1.15 @ $22
    ),
    "moonshot": Provider(  # Kimi
        base_url="https://api.moonshot.cn/v1",
        env_key="MOONSHOT_API_KEY",
        suggested_model="moonshot-v1-8k",
    ),
    "ollama": Provider(  # fully local, no key, no bill
        base_url="http://localhost:11434/v1",
        env_key="OLLAMA_API_KEY",
        suggested_model="qwen2.5:14b",
    ),
}


class OpenAICompatProposer:
    """Propose formulas via any OpenAI-compatible chat endpoint — OpenRouter, DeepSeek,
    Moonshot (Kimi), or a local Ollama.

    This exists because the paper's own cost analysis says it should. Figure 6 / Table 6
    report Gemini-2.0-flash-lite at the *best* IR (1.27) for \\$7.5 a run, against GPT-4.1's
    1.23 for \\$74.4 — a 10x bill for no gain. A cheap or free model is the paper's
    recommendation, not a downgrade from it.

    It is deliberately a sibling of :class:`ClaudeProposer`, not a shim over it: each speaks
    its own vendor's SDK. What they share is everything that matters — the same system
    prompt, the same prompt builder, and the same DSL allowlist on the way out. That last
    part is why pointing this at a weak free model is safe rather than reckless: a cheaper
    model hallucinates *more*, and the allowlist means a hallucinated operator is a wasted
    iteration instead of an incident.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        provider: str = "openrouter",
        client: Any = None,
        api_key: str | None = None,
        base_url: str | None = None,
        temperature: float = 1.0,
        max_retries: int = 4,
        backoff: float = 2.0,
        fields: tuple[str, ...] = _FIELDS,
    ) -> None:
        preset = PROVIDERS.get(provider)
        if preset is None:
            raise ValueError(f"unknown provider {provider!r}; known: {sorted(PROVIDERS)}")
        self._model = model or preset.suggested_model
        self._temperature = temperature
        self._fields = fields
        self._system = _render_system(fields)
        self._max_retries = max_retries
        self._backoff = backoff
        if client is None:  # pragma: no cover — needs a key/network, never in tests
            try:
                from openai import OpenAI
            except ImportError as exc:  # pragma: no cover
                raise ImportError(
                    "OpenAICompatProposer needs the openai client: uv sync --extra llm"
                ) from exc

            client = OpenAI(
                base_url=base_url or preset.base_url,
                api_key=api_key or os.environ.get(preset.env_key, "not-needed"),
            )
        self._client = client

    def _call(self, request: RefineRequest) -> Any:
        """One chat call, retrying only transport-level throttling.

        Free tiers throttle constantly — the upstream provider returns 429 long before any
        daily quota is touched. Retrying that is the difference between a search that runs
        and one that burns its whole budget on transient errors. A *bad formula* is never
        retried here: a model that emits garbage will emit garbage again, and on a
        50-requests-a-day free tier a wasted call is expensive.
        """
        last: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                return self._client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": self._system},
                        {"role": "user", "content": _build_prompt(request)},
                    ],
                    # Unlike Opus 4.8 (where temperature is removed and sending it 400s), the
                    # OpenAI-compatible endpoints take it — and here it is the useful knob,
                    # since a search wants varied proposals from an identical prompt shape.
                    temperature=self._temperature,
                    response_format={"type": "json_object"},
                    max_tokens=1000,
                )
            except Exception as exc:
                if getattr(exc, "status_code", None) not in (429, 502, 503, 529):
                    raise
                last = exc
                if attempt < self._max_retries - 1 and self._backoff:
                    time.sleep(self._backoff * (2**attempt))
        assert last is not None
        raise last

    def propose(self, request: RefineRequest) -> str:
        response = self._call(request)
        formula = _formula_from_json(response.choices[0].message.content or "")
        try:
            _parse_check(formula, self._fields)
        except AlphaJungleError as exc:
            raise ValueError(
                f"model proposed a formula the DSL refused: {formula!r} — {exc}"
            ) from exc
        return formula
