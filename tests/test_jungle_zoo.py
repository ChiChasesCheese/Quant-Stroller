"""Spec for the effective alpha repository (quant.alpha.jungle.zoo).

The paper's ``F_zoo``: the accepted alphas the search has found so far. It is read by three
callers — FSA (mines frequent motifs across it), the proposer (few-shot examples of what
worked), and diversity scoring (is a candidate correlated with what we already hold?) — so its
job is to hold formulas + their scores and answer "what's in you" cheaply.
"""

from __future__ import annotations

import pytest

from quant.alpha.jungle.zoo import AlphaEntry, AlphaZoo


def test_empty_zoo_has_no_entries() -> None:
    zoo = AlphaZoo()
    assert len(zoo) == 0
    assert zoo.formulas() == []


def test_add_returns_entry_and_is_retrievable() -> None:
    zoo = AlphaZoo()
    entry = zoo.add("Ma(close, 5)", effectiveness=0.03)
    assert isinstance(entry, AlphaEntry)
    assert entry.formula == "Ma(close, 5)"
    assert entry.effectiveness == pytest.approx(0.03)
    assert zoo.formulas() == ["Ma(close, 5)"]
    assert len(zoo) == 1


def test_duplicate_formula_is_not_added_twice() -> None:
    """The search re-derives the same string constantly; the zoo must stay a set."""
    zoo = AlphaZoo()
    zoo.add("Ma(close, 5)", effectiveness=0.03)
    zoo.add("Ma(close, 5)", effectiveness=0.09)
    assert len(zoo) == 1
    assert zoo.formulas() == ["Ma(close, 5)"]


def test_duplicate_keeps_the_better_effectiveness() -> None:
    """Re-scoring on more data may improve a known alpha — keep the best seen."""
    zoo = AlphaZoo()
    zoo.add("Ma(close, 5)", effectiveness=0.03)
    zoo.add("Ma(close, 5)", effectiveness=0.09)
    assert zoo.entries()[0].effectiveness == pytest.approx(0.09)


def test_top_returns_entries_ranked_by_effectiveness() -> None:
    zoo = AlphaZoo()
    zoo.add("Ma(close, 5)", effectiveness=0.01)
    zoo.add("Std(close, 10)", effectiveness=0.05)
    zoo.add("Pct(close, 3)", effectiveness=0.03)
    assert [e.formula for e in zoo.top(2)] == ["Std(close, 10)", "Pct(close, 3)"]


def test_top_on_empty_zoo_is_empty() -> None:
    assert AlphaZoo().top(5) == []


def test_zoo_respects_capacity_evicting_the_weakest() -> None:
    """The paper caps the repository; a bounded zoo must drop its worst, not its oldest."""
    zoo = AlphaZoo(capacity=2)
    zoo.add("a", effectiveness=0.05)
    zoo.add("b", effectiveness=0.01)
    zoo.add("c", effectiveness=0.03)
    assert len(zoo) == 2
    assert sorted(zoo.formulas()) == ["a", "c"]


def test_adding_an_alpha_too_weak_to_make_the_cut_returns_none() -> None:
    """A full zoo can reject the newcomer outright — the common case late in a search, when
    the zoo holds good alphas and most proposals are worse. `add` must report that honestly
    rather than claiming to hold something it evicted."""
    zoo = AlphaZoo(capacity=2)
    zoo.add("a", effectiveness=0.05)
    zoo.add("b", effectiveness=0.04)
    assert zoo.add("weak", effectiveness=0.001) is None
    assert "weak" not in zoo.formulas()
    assert len(zoo) == 2
