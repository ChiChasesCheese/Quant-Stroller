"""Compile formula strings into panel factors — the gate for internet-sourced alphas.

The 2026 alpha sweep (research/alpha2026_sweep.py) executes signal formulas collected
from papers/blogs/repos. Those strings are reviewed by a human before they land in the
candidates file, but the compiler still refuses the dangerous and the non-causal by
construction:

* expression-only (``ast.parse(mode="eval")``) — no statements, no assignments;
* AST allowlist — names limited to the offered panels + ``np``/``pd``; no dunder
  attributes, no ``import``, no subscripted builtins escape;
* **causality**: any negative ``shift`` argument is refused — with daily panels and
  past-only rolling windows, ``shift(-k)`` is the one construct that reads the future.

Runtime contract: the compiled callable takes ``{open_, high, low, close, volume}``
wide DataFrames (date x ticker) and returns a same-shape DataFrame where **higher =
more long**.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

PANEL_NAMES = ("open_", "high", "low", "close", "volume")
_ALLOWED_MODULES = {"np", "pd"}
# Safe, value-level builtins real collected formulas use (sum over generators,
# astype(float), len in rolling apply). No IO, no reflection, no imports.
_SAFE_BUILTINS = {
    "sum": sum,
    "len": len,
    "float": float,
    "int": int,
    "abs": abs,
    "min": min,
    "max": max,
    "range": range,
    "sorted": sorted,
}


class FormulaError(ValueError):
    pass


def _validate(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise FormulaError(f"underscore attribute {node.attr!r} is not allowed")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise FormulaError(f"underscore name {node.id!r} is not allowed")
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id not in (
                _ALLOWED_MODULES | set(_SAFE_BUILTINS)
            ):
                # bare calls: np/pd namespaces, safe builtins, and lambda params only
                raise FormulaError(f"bare call to {func.id!r} is not allowed")
            if isinstance(func, ast.Attribute) and func.attr == "shift":
                for arg in list(node.args) + [kw.value for kw in node.keywords]:
                    if (isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub)) or (
                        isinstance(arg, ast.Constant) and _is_negative(arg.value)
                    ):
                        raise FormulaError("negative shift is lookahead — refused")


def _is_negative(value: object) -> bool:
    return isinstance(value, int | float) and value < 0


def compile_formula(
    formula: str, *, names: tuple[str, ...] = PANEL_NAMES
) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Compile one formula string; raises :class:`FormulaError` on anything unsafe.

    ``names`` are the data-panel variables the formula may reference — default is the
    OHLCV set, but the decoupled alpha queue passes the resolved bundle's keys so a
    formula can read declared non-price panels (e.g. ``pe``/``roe`` for fundamentals).
    Only names present in the panels dict at call time are injected; the AST safety
    gate (no dunders, no bare non-np/pd/builtin calls, no negative shift) is unchanged.
    """
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"not a valid expression: {exc}") from exc
    _validate(tree)
    code = compile(tree, "<formula>", "eval")

    def factor(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
        # everything goes into GLOBALS: lambda bodies resolve free names against
        # globals, not the caller's locals — locals-only namespaces break every
        # immediately-applied-lambda formula.
        allowed = names if names is not PANEL_NAMES else PANEL_NAMES
        namespace: dict[str, Any] = {n: panels[n] for n in allowed if n in panels}
        namespace.update({"np": np, "pd": pd, "__builtins__": dict(_SAFE_BUILTINS)})
        try:
            out = eval(code, namespace)
        except NameError as exc:
            raise FormulaError(f"unknown name in formula: {exc}") from exc
        if not isinstance(out, pd.DataFrame):
            raise FormulaError(f"formula returned {type(out).__name__}, want DataFrame")
        return out

    return factor
