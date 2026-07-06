"""quant.alpha.formulaic — compile untrusted-ish formula strings into panel factors.

The 2026 alpha sweep feeds internet-sourced formula strings through this compiler;
the compiler is the gate that makes that safe and causal: no lookahead constructs,
no namespace escapes, expression-only. A formula that fails the static checks never
executes at all.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.formulaic import FormulaError, compile_formula

IDX = pd.date_range("2024-01-01", periods=60, freq="B", tz="UTC")


def _panels() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(7)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (60, 4)), axis=0)),
        index=IDX,
        columns=["A", "B", "C", "D"],
    )
    return {
        "open_": close * 0.999,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": close * 0 + 1000.0,
    }


def test_compiles_and_evaluates_momentum() -> None:
    fn = compile_formula("(close.shift(5) / close.shift(21)).rank(axis=1)")
    out = fn(_panels())
    assert out.shape == (60, 4)
    assert isinstance(out, pd.DataFrame)


def test_rejects_negative_shift_lookahead() -> None:
    with pytest.raises(FormulaError, match="lookahead"):
        compile_formula("close.shift(-1) / close")


def test_rejects_namespace_escape() -> None:
    for bad in (
        "__import__('os').system('x')",
        "open('/etc/passwd')",
        "close.attrs.__class__",
    ):
        with pytest.raises(FormulaError):
            compile_formula(bad)


def test_rejects_statements_only_expressions() -> None:
    with pytest.raises(FormulaError):
        compile_formula("x = close")


def test_lambda_bodies_resolve_panels_and_safe_builtins() -> None:
    """Real collected formulas wrap logic in immediately-applied lambdas and use a
    handful of safe builtins (sum/len/float) — both must work: eval namespaces go
    into globals (lambdas capture globals, not caller locals)."""
    fn = compile_formula(
        "(lambda r: sum(r.shift(k) for k in [1, 2]).mul((r > 0).astype(float)).rank(axis=1))"
        "(close.pct_change())"
    )
    out = fn(_panels())
    assert out.shape == (60, 4)


def test_runtime_uses_only_offered_panels() -> None:
    fn = compile_formula("close / volume")
    out = fn(_panels())
    assert float(out.iloc[0, 0]) == pytest.approx(100 * np.exp(0) / 1000, rel=0.2)
    with pytest.raises(FormulaError, match="unknown name"):
        compile_formula("close / turnover")(_panels())
