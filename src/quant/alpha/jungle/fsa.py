"""Frequent Subtree Avoidance — the paper's regularizer on generation (eq. 11-12).

An LLM asked repeatedly for "a good alpha" converges on its own cliches. The paper's figure
shows exactly this: `Pct(close, t)` and `close-vwap` recur across the repository until the
search is really re-deriving one idea with different windows. FSA mines the recurring motifs
and tells the generator to avoid them, pushing the search into structurally new regions of the
formula space (the paper's Figure 5: FSA finds more effective alphas per generation).

Two details make it work:

* **Abstraction.** A motif's numeric literals collapse to ``t``, so ``Pct(close, 20)`` and
  ``Pct(close, 5)`` are one cliche. Swapping a window is not a new idea.
* **Closedness.** A motif is kept only if no larger motif has the same support. If
  ``close-vwap`` only ever shows up inside ``Std(close-vwap, t)``, the Std is the real
  pattern; reporting both would double-count one cliche and over-forbid.

Bare field names are deliberately not motifs — every alpha mentions ``close``, and forbidding
it would forbid the language itself.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Sequence

# Numeric literals collapse to this placeholder. It is a valid Python identifier on purpose:
# an abstracted motif must itself re-parse so we can test subtree containment structurally
# rather than by string matching.
WINDOW = "t"


def _render(node: ast.AST) -> str:
    """Canonical string for a node, with numeric literals abstracted to ``t``."""
    if isinstance(node, ast.Call):
        name = getattr(node.func, "id", "?")
        return f"{name}({','.join(_render(a) for a in node.args)})"
    if isinstance(node, ast.BinOp):
        return f"({_render(node.left)}{_OPS.get(type(node.op), '?')}{_render(node.right)})"
    if isinstance(node, ast.UnaryOp):
        return f"({_UNARY.get(type(node.op), '?')}{_render(node.operand)})"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return WINDOW  # the abstraction: any window/constant is the same motif
    return "?"


_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**"}
_UNARY = {ast.USub: "-", ast.UAdd: "+"}


def _is_motif(node: ast.AST) -> bool:
    """Only operator nodes are motifs — a bare ``close`` or literal is not a pattern."""
    return isinstance(node, (ast.Call, ast.BinOp, ast.UnaryOp))


def abstract_subtrees(formula: str) -> set[str]:
    """``Ḡ(f)``: every abstracted operator subtree of ``formula``.

    Raises ``SyntaxError`` if the formula does not parse.
    """
    tree = ast.parse(formula, mode="eval")
    return {_render(n) for n in ast.walk(tree) if _is_motif(n)}


def support(motif: str, formulas: Sequence[str]) -> float:
    """Paper eq. 11: the fraction of ``formulas`` whose subtree set contains ``motif``."""
    if not formulas:
        return 0.0
    hits = 0
    for f in formulas:
        try:
            if motif in abstract_subtrees(f):
                hits += 1
        except SyntaxError:
            continue
    return hits / len(formulas)


def _contains(outer: str, inner: str) -> bool:
    """True if ``inner`` is a *proper* subtree of ``outer`` (both already abstracted)."""
    if outer == inner:
        return False
    try:
        return inner in abstract_subtrees(outer)
    except SyntaxError:
        return False


def frequent_subtrees(
    formulas: Sequence[str],
    *,
    top_k: int = 5,
    min_support: float = 0.0,
) -> list[str]:
    """The top-``k`` most frequent **closed** motifs across ``formulas``, most frequent first.

    Closed = no strictly larger motif has the same support, so each returned motif is a
    distinct cliche rather than a fragment of one.
    """
    candidates: set[str] = set()
    for f in formulas:
        try:
            candidates |= abstract_subtrees(f)
        except SyntaxError:
            continue
    scored = {m: support(m, formulas) for m in candidates}
    scored = {m: s for m, s in scored.items() if s > 0 and s >= min_support}

    closed = [
        m
        for m, s in scored.items()
        # drop m if some larger motif that contains it is equally common — the larger one is
        # the real pattern
        if not any(other != m and s == s2 and _contains(other, m) for other, s2 in scored.items())
    ]
    # sort by support desc, then by size desc (prefer the more specific cliche), then name for
    # a deterministic order the tests and the LLM prompt can rely on
    closed.sort(key=lambda m: (-scored[m], -len(m), m))
    return closed[:top_k]


def forbidden_subtrees(zoo: object, *, top_k: int = 5, min_support: float = 0.0) -> frozenset[str]:
    """``G_forbidden``: the motifs the generator must avoid, mined from the zoo's formulas.

    Takes anything with a ``formulas()`` method (i.e. :class:`~quant.alpha.jungle.zoo.AlphaZoo`).
    """
    formulas = list(zoo.formulas())  # type: ignore[attr-defined]
    return frozenset(frequent_subtrees(formulas, top_k=top_k, min_support=min_support))


def violates(formula: str, forbidden: Iterable[str]) -> bool:
    """Paper eq. 12: does ``formula`` reuse any forbidden motif (``Ḡ(f) ∩ G_forbidden ≠ ∅``)?"""
    forbidden = set(forbidden)
    if not forbidden:
        return False
    try:
        return bool(abstract_subtrees(formula) & forbidden)
    except SyntaxError:
        return False
