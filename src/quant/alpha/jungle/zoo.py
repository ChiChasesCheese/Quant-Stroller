"""The effective alpha repository — the paper's ``F_zoo``.

Everything the search has accepted so far. Three callers read it and each wants a different
view, which is why it is a module and not a bare list:

* :mod:`~quant.alpha.jungle.fsa` mines frequent motifs across :meth:`AlphaZoo.formulas`;
* :mod:`~quant.alpha.jungle.proposer` few-shots the LLM on :meth:`AlphaZoo.top` ("here is what
  worked");
* :mod:`~quant.alpha.jungle.score` measures a candidate's diversity against what we hold.

Two invariants earn their keep: the zoo is a **set** over formula strings (an MCTS re-derives
the same string constantly, and a duplicated alpha would inflate the FSA support counts and
the diversity denominator), and it is **bounded** — at capacity the weakest alpha is evicted,
never the oldest, so a long search converges on quality rather than recency.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AlphaEntry:
    """One accepted alpha: the formula string and the effectiveness it earned."""

    formula: str
    effectiveness: float


class AlphaZoo:
    """A bounded, de-duplicated set of effective alphas, ranked by effectiveness.

    ``capacity=None`` (default) is unbounded; a positive capacity evicts the weakest entry
    once exceeded.
    """

    def __init__(self, capacity: int | None = None) -> None:
        if capacity is not None and capacity <= 0:
            raise ValueError(f"capacity must be positive, got {capacity}")
        self._capacity = capacity
        self._by_formula: dict[str, AlphaEntry] = {}

    def __len__(self) -> int:
        return len(self._by_formula)

    def add(self, formula: str, *, effectiveness: float) -> AlphaEntry | None:
        """Insert ``formula``, keeping the better effectiveness if already known.

        Returns the entry now held for that formula (which may carry a previously-recorded,
        higher effectiveness), or ``None`` when a full zoo rejected it for being weaker than
        everything already held — the common case late in a search, once the zoo is good and
        most proposals are not."""
        existing = self._by_formula.get(formula)
        if existing is not None:
            if effectiveness > existing.effectiveness:
                self._by_formula[formula] = AlphaEntry(formula, effectiveness)
            return self._by_formula[formula]
        self._by_formula[formula] = AlphaEntry(formula, effectiveness)
        self._evict_to_capacity()
        return self._by_formula.get(formula)  # None if the newcomer was the one evicted

    def _evict_to_capacity(self) -> None:
        if self._capacity is None or len(self._by_formula) <= self._capacity:
            return
        for entry in sorted(self._by_formula.values(), key=lambda e: e.effectiveness)[
            : len(self._by_formula) - self._capacity
        ]:
            del self._by_formula[entry.formula]

    def entries(self) -> list[AlphaEntry]:
        """All entries, most effective first."""
        return sorted(self._by_formula.values(), key=lambda e: e.effectiveness, reverse=True)

    def formulas(self) -> list[str]:
        """All formula strings, most effective first."""
        return [e.formula for e in self.entries()]

    def top(self, n: int) -> list[AlphaEntry]:
        """The ``n`` most effective entries (fewer if the zoo is smaller)."""
        return self.entries()[:n]
