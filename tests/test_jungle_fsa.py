"""Spec for Frequent Subtree Avoidance (quant.alpha.jungle.fsa) — the paper's eq. 11-12.

An LLM asked repeatedly for "a good alpha" converges on its own cliches: the paper's own
figure shows the motifs `Pct(close, t)` and `close-vwap` recurring across the repository.
FSA mines those motifs and forbids them, pushing the search into structurally new regions.

Two details from the paper carry the idea:

* motifs are **abstracted** — the window is a variable `t`, so `Pct(close, 20)` and
  `Pct(close, 5)` are the same cliche;
* only **closed** motifs are kept — if a motif always appears inside a bigger one with the
  same support, the bigger one is the real pattern.
"""

from __future__ import annotations

from quant.alpha.jungle.fsa import (
    abstract_subtrees,
    forbidden_subtrees,
    frequent_subtrees,
    support,
    violates,
)
from quant.alpha.jungle.zoo import AlphaZoo


# ------------------------------------------------------------------- abstraction
def test_subtrees_of_a_call_abstract_the_window_constant() -> None:
    assert "Pct(close,t)" in abstract_subtrees("Pct(close, 20)")


def test_same_shape_with_a_different_window_yields_the_same_motif() -> None:
    """The whole point: `Pct(close,5)` and `Pct(close,20)` are one cliche, not two."""
    assert abstract_subtrees("Pct(close, 5)") == abstract_subtrees("Pct(close, 20)")


def test_binary_arithmetic_is_a_motif() -> None:
    assert "(close-vwap)" in abstract_subtrees("close - vwap")


def test_nested_formula_yields_motifs_for_every_operator_node() -> None:
    got = abstract_subtrees("Std(close - vwap, 25)")
    assert "(close-vwap)" in got
    assert "Std((close-vwap),t)" in got


def test_bare_field_names_are_not_motifs() -> None:
    """Every alpha mentions `close`; forbidding it would forbid the language itself."""
    assert abstract_subtrees("Pct(close, 20)") == {"Pct(close,t)"}


# ---------------------------------------------------------------------- support
def test_support_is_the_fraction_of_zoo_formulas_containing_the_motif() -> None:
    zoo = ["Pct(close, 20)", "Pct(close, 5)", "Std(vwap, 10)", "Ma(volume, 3)"]
    assert support("Pct(close,t)", zoo) == 0.5


def test_support_of_an_absent_motif_is_zero() -> None:
    assert support("Corr(open,close,t)", ["Pct(close, 20)"]) == 0.0


def test_support_of_an_empty_zoo_is_zero() -> None:
    assert support("Pct(close,t)", []) == 0.0


# ------------------------------------------------------------ frequent + closed
def test_frequent_subtrees_ranks_by_support_and_caps_at_top_k() -> None:
    zoo = ["Pct(close, 20)", "Pct(close, 5)", "Pct(close, 9)", "Std(vwap, 10)"]
    assert frequent_subtrees(zoo, top_k=1) == ["Pct(close,t)"]


def test_frequent_subtrees_drops_motifs_below_min_support() -> None:
    zoo = ["Pct(close, 20)", "Std(vwap, 10)", "Ma(volume, 3)", "Skew(low, 4)"]
    assert frequent_subtrees(zoo, top_k=5, min_support=0.5) == []


def test_closed_filtering_keeps_the_bigger_motif_when_support_is_identical() -> None:
    """`close-vwap` only ever appears inside `Std(close-vwap,t)` here, so the real recurring
    pattern is the Std — reporting both would double-count one cliche."""
    zoo = ["Std(close - vwap, 25)", "Std(close - vwap, 40)"]
    got = frequent_subtrees(zoo, top_k=5)
    assert "Std((close-vwap),t)" in got
    assert "(close-vwap)" not in got


def test_a_motif_that_also_appears_alone_survives_closed_filtering() -> None:
    """Here `close-vwap` has strictly higher support than the Std, so it is its own pattern."""
    zoo = ["Std(close - vwap, 25)", "Skew(close - vwap, 30)"]
    got = frequent_subtrees(zoo, top_k=5)
    assert "(close-vwap)" in got


# ---------------------------------------------------- the constraint (eq. 12)
def test_forbidden_subtrees_reads_the_zoo() -> None:
    zoo = AlphaZoo()
    zoo.add("Pct(close, 20)", effectiveness=0.03)
    zoo.add("Pct(close, 5)", effectiveness=0.02)
    assert "Pct(close,t)" in forbidden_subtrees(zoo, top_k=3)


def test_violates_is_true_when_a_formula_reuses_a_forbidden_motif() -> None:
    assert violates("Ma(Pct(close, 9), 5)", {"Pct(close,t)"})


def test_violates_ignores_the_window_used() -> None:
    """Swapping 20 for 9 is not a new idea — that is exactly the cliche FSA blocks."""
    assert violates("Pct(close, 9)", {"Pct(close,t)"})


def test_violates_is_false_for_a_structurally_new_formula() -> None:
    assert not violates("Corr(open, volume, 10)", {"Pct(close,t)"})


def test_no_forbidden_motifs_means_nothing_violates() -> None:
    assert not violates("Pct(close, 20)", set())
