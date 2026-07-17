"""quant.alpha.generator — combinatorial formulaic-alpha generator.

Generates interpretable factor formulas by permuting {field, operator, window} over a
set of mechanism families (and optional pairwise composites). Every emitted formula must
be compilable (AST-safe, causal) and produce a right-shape signal — the generator's
contract is "only well-formed causal candidates leave here". Deterministic (no RNG in
the enumerated path) so a routine re-run proposes the same pool.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.formulaic import compile_formula
from quant.alpha.generator import generate_formulas

IDX = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")


def _panels() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (400, 6)), axis=0)),
        index=IDX,
        columns=[f"S{i}" for i in range(6)],
    )
    return {
        "open_": close * 0.999,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": pd.DataFrame(
            rng.integers(1e5, 1e6, (400, 6)).astype(float), index=IDX, columns=close.columns
        ),
    }


def test_generates_many_distinct_causal_formulas() -> None:
    specs = generate_formulas()
    assert len(specs) >= 40
    ids = [s["id"] for s in specs]
    assert len(ids) == len(set(ids))  # unique ids
    formulas = [s["formula"] for s in specs]
    assert len(formulas) == len(set(formulas))  # deduped
    for s in specs:
        assert {"id", "formula", "family", "mechanism"} <= set(s)


def test_every_generated_formula_compiles_and_evaluates() -> None:
    panels = _panels()
    for s in generate_formulas():
        out = compile_formula(s["formula"])(panels)  # raises FormulaError if unsafe/non-causal
        assert isinstance(out, pd.DataFrame)
        assert out.shape == panels["close"].shape, s["formula"]


def test_pairwise_composites_expand_the_pool() -> None:
    base = generate_formulas(pairwise=False)
    withp = generate_formulas(pairwise=True)
    assert len(withp) > len(base)  # composites add candidates


def test_windows_scale_the_pool() -> None:
    few = generate_formulas(windows=(20,))
    more = generate_formulas(windows=(10, 20, 60))
    assert len(more) > len(few)


def test_deterministic() -> None:
    a = [s["formula"] for s in generate_formulas()]
    b = [s["formula"] for s in generate_formulas()]
    assert a == b
