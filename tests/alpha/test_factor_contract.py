"""Conformance test for the ``Factor`` seam (``quant.alpha.base.Factor``).

Three of the four extension-point ABCs had no shared contract test (2026-08-07 decoupling audit,
``| Factor | 7+ | ❌ 缺失 |``); this file closes the ``Factor`` one. Rather than a bespoke test per
factor, every concrete subclass is driven through the *contract the base class promises*:

* ``compute(bars)`` returns a float ``Series`` aligned to ``bars.index`` -- same length, same labels,
  no reindex, no silent row drop;
* ``__call__`` is the seam that NAMES the column: ``compute`` may return whatever pandas happened to
  carry through (``Momentum`` returns a series still named ``close``), and ``Factor.__call__``
  renames it to ``self.name``. Downstream frames key on that name, so it is part of the contract
  while ``compute``'s own name is not;
* the series is **causal**. Checked the same way ``tests/strategy/test_portfolio_strategy_contract.py``
  checks it for ``PortfolioStrategy`` -- by truncation invariance: the value at bar t must not change
  when every bar after t is deleted. A factor that peeks forward fails here;
* ``compute`` does not mutate the bars it is handed (the caller reuses one frame across factors).

The registry is the part that has to not rot. ``tests/strategy/test_portfolio_strategy_contract.py``
is hand-maintained and the audit found it had silently missed ``OvernightAnomaly``; a conformance
suite that a new adapter can quietly skip is worth very little. So ``_factors()`` is not trusted:
:func:`_declared_factor_subclasses` AST-scans ``src/quant`` for every ``class X(Factor)`` (no imports,
so a subclass in a module nothing imports is still found) and the two sets must be equal. Adding an
eighth ``Factor`` anywhere under ``src/quant`` fails this file until it is covered.

Standing caveat, recorded here because it is the reason this seam is easy to get wrong: as of writing
the ``Factor`` ABC has **zero production callers** -- all 7 subclasses are instantiated only by tests,
and the strategies that need these quantities (``bb_reversion``, ``overnight_anomaly``, the momentum
family) recompute them inline instead. See ``docs/architecture/seams.md`` and the disposition note on
beads ticket ``qs-e1nu.5``. These tests pin the contract as it stands; they are deliberately silent
on whether the seam should survive.
"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.alpha.base import Factor
from quant.alpha.earnings_preannouncement import PreannounceSurpriseFactor
from quant.alpha.linreg_slope import LinregR2, LinregSlope
from quant.alpha.overnight import IntradayReturn, OvernightMomentum
from quant.alpha.price_vol import BBPercentB, Momentum, Reversal, Volatility

_N = 260
_CODE = "AAA.XSHE"
# Bar 60 of ``_bars()`` -- early enough that the announcement is live on BOTH sides of the
# truncation point, so the causality check compares real values rather than NaN to NaN.
_PUB = pd.date_range("2020-01-01", periods=61, freq="B", tz="UTC")[-1]


def _bars(n: int = _N) -> pd.DataFrame:
    """Deterministic OHLCV bars in the shape every ``Factor`` is handed: a ``ts`` column plus
    open/high/low/close/volume on a positional index.

    Open and close deliberately differ. A flat ``open == close`` frame -- which is what the older
    per-factor tests use -- makes ``IntradayReturn`` identically zero, and a look-ahead bug in a
    series of zeros is invisible.
    """
    rng = np.random.default_rng(7)
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, size=n)))
    open_ = close * (1.0 + rng.normal(0.0, 0.004, size=n))
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.003, size=n)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.003, size=n)))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.integers(1_000, 10_000, size=n).astype(float),
        }
    )


def _forecast() -> pd.DataFrame:
    """A one-row fin_forecast frame, the only constructor argument ``PreannounceSurpriseFactor``
    needs beyond the bars."""
    return pd.DataFrame(
        {
            "code": [_CODE],
            "pub_date": [_PUB],
            "profit_ratio_min": [20.0],
            "profit_ratio_max": [60.0],
        }
    )


def _factors() -> list[tuple[str, Factor]]:
    """Every concrete ``Factor`` in ``src/quant``, instantiated. Enforced complete by
    :func:`test_every_factor_subclass_under_src_is_covered`."""
    return [
        ("momentum", Momentum(window=20)),
        ("reversal", Reversal(window=5)),
        ("volatility", Volatility(window=20)),
        ("bb_pctb", BBPercentB(window=20, num_std=2.0)),
        ("linreg_slope", LinregSlope(window=20)),
        ("linreg_r2", LinregR2(window=20)),
        ("overnight_momentum", OvernightMomentum(window=20)),
        ("intraday_return", IntradayReturn(window=20)),
        ("preannounce_surprise", PreannounceSurpriseFactor(_forecast(), _CODE, stale_days=1000)),
    ]


IDS = [name for name, _ in _factors()]
FACTORS = [f for _, f in _factors()]


# --------------------------------------------------------------------------------- the contract


@pytest.mark.parametrize("factor", FACTORS, ids=IDS)
def test_compute_returns_a_float_series_aligned_to_bars(factor: Factor) -> None:
    """A factor produces one column *for these bars*: same index, same order, floats, no infinities.

    An ``inf`` is called out separately from a NaN because it survives arithmetic -- one divide by a
    zero-width band poisons every rolling window that touches it, whereas NaN is the honest "no value
    here" every downstream consumer already handles.
    """
    bars = _bars()
    out = factor.compute(bars)

    assert isinstance(out, pd.Series)
    assert out.index.equals(bars.index), "output must be aligned to the bars it was computed from"
    assert len(out) == len(bars)
    assert pd.api.types.is_float_dtype(out), f"expected float dtype, got {out.dtype}"
    assert not np.isinf(out.to_numpy(dtype=float)).any(), "inf poisons downstream rolling windows"
    # Without this the whole suite could pass vacuously on an all-NaN series.
    assert out.notna().any(), "no value at all on well-formed bars makes every other check vacuous"


@pytest.mark.parametrize("factor", FACTORS, ids=IDS)
def test_call_names_the_series_after_the_factor(factor: Factor) -> None:
    """``__call__`` is the naming seam. ``compute`` is free to return whatever pandas propagated
    (``Momentum`` hands back a series still called ``close``); it is ``Factor.__call__`` that stamps
    ``self.name`` on it, and callers key their frames on that."""
    assert isinstance(factor.name, str) and factor.name, "a factor must declare a non-empty name"
    assert factor(_bars()).name == factor.name


def test_factor_names_are_distinct() -> None:
    """Two factors sharing a name collide silently once their columns land in the same frame --
    the second overwrites the first, and the loss looks like a data problem."""
    names = [f.name for f in FACTORS]
    assert len(set(names)) == len(names), f"duplicate factor names: {sorted(names)}"


@pytest.mark.parametrize("factor", FACTORS, ids=IDS)
def test_factor_is_causal(factor: Factor) -> None:
    """Truncation invariance: deleting every bar after t leaves the values up to t unchanged.

    This is the whole reason a factor can be backtested. Any use of a future bar -- a centred
    rolling window, a ``bfill``, a full-sample mean or z-score, an event panel that stamps a value
    before its publication date -- moves at least one earlier value when the tail is removed.
    """
    bars = _bars()
    k = len(bars) - 40
    full = factor.compute(bars).to_numpy(dtype=float)
    trunc = factor.compute(bars.iloc[:k]).to_numpy(dtype=float)

    assert len(trunc) == k
    np.testing.assert_allclose(full[:k], trunc, atol=1e-12, err_msg="look-ahead detected")


@pytest.mark.parametrize("factor", FACTORS, ids=IDS)
def test_compute_does_not_mutate_the_bars(factor: Factor) -> None:
    """One bars frame is handed to many factors in a row. A factor that writes a scratch column or
    coerces a dtype in place changes what every later factor sees, and the corruption surfaces as an
    order-dependent result somewhere else entirely."""
    bars = _bars()
    before = bars.copy(deep=True)
    factor.compute(bars)
    pd.testing.assert_frame_equal(bars, before)


# ------------------------------------------------------------------- the registry cannot go stale


_SRC = Path(__file__).resolve().parents[2] / "src"


def _qualname(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _module_name(path: Path) -> str:
    parts = path.relative_to(_SRC).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` rendered back to a string; ``None`` for anything that is not a plain dotted name."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


def _factor_bindings(tree: ast.Module, path: Path, known: set[str]) -> tuple[set[str], set[str]]:
    """What this module calls ``Factor``: ``(direct names, module aliases)``.

    Direct names come from ``from quant.alpha.base import Factor`` (honouring ``as``) or from
    importing an already-known subclass. Module aliases come from ``from quant.alpha import base`` /
    ``import quant.alpha.base as b``, which make ``base.Factor`` a valid way to write the same base
    class. Only imports out of ``quant.alpha`` count, so an unrelated class that happens to be
    called ``Factor`` elsewhere in the tree cannot be mistaken for this ABC; relative imports are
    accepted only from inside ``quant/alpha``, which is where they would resolve to. The module that
    *defines* ``Factor`` never imports it, so it is seeded instead.
    """
    inside_alpha = (_SRC / "quant" / "alpha") in path.parents
    defines_abc = path == _SRC / "quant" / "alpha" / "base.py"
    names: set[str] = {"Factor"} if defines_abc else set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("quant.alpha"):
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom):
            absolute = (node.module or "").startswith("quant.alpha")
            if not (absolute or (node.level and inside_alpha)):
                continue
            for alias in node.names:
                bound = names if alias.name in known else modules
                bound.add(alias.asname or alias.name)
    return names, modules


def _inherits_factor(
    node: ast.ClassDef, names: set[str], modules: set[str], known: set[str]
) -> bool:
    """Does this ``class`` statement name ``Factor`` (or a known subclass) as a base?"""
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id in names:
            return True
        if isinstance(base, ast.Attribute) and base.attr in known:
            prefix = _dotted(base.value) or ""
            if prefix in modules or prefix.startswith("quant.alpha"):
                return True
    return False


def _declared_factor_subclasses() -> set[str]:
    """Every ``class X(Factor)`` under ``src/quant``, found by reading source rather than importing.

    Import-based discovery (``Factor.__subclasses__()``) only ever sees modules something already
    imported -- which is exactly the blind spot that lets an unreferenced factor go untested. The
    scan runs to a fixpoint so a subclass of a subclass is caught as well.
    """
    files = sorted((_SRC / "quant").rglob("*.py"))
    trees = {p: ast.parse(p.read_text(encoding="utf-8")) for p in files}
    known = {"Factor"}
    found: set[str] = set()
    while True:
        grew = False
        for path, tree in trees.items():
            names, modules = _factor_bindings(tree, path, known)
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                if not _inherits_factor(node, names, modules, known):
                    continue
                qual = f"{_module_name(path)}.{node.name}"
                if qual not in found:
                    found.add(qual)
                    known.add(node.name)
                    grew = True
        if not grew:
            return found


def test_every_factor_subclass_under_src_is_covered() -> None:
    """The guard that keeps this file honest: the parametrised registry above must equal the set of
    ``Factor`` subclasses that actually exist. An eighth factor fails here until it is covered."""
    declared = _declared_factor_subclasses()
    covered = {_qualname(type(f)) for f in FACTORS}
    assert declared, "the AST scan found no Factor subclasses at all -- the scan itself is broken"
    assert declared == covered, (
        "Factor subclasses out of sync with _factors(). "
        f"uncovered={sorted(declared - covered)} stale={sorted(covered - declared)}"
    )

    # Cross-check from the other direction: nothing built at runtime (a `type()` call, a subclass
    # defined outside src/quant that got imported) escapes the source scan.
    def _descendants(cls: type) -> set[type]:
        subs = set(cls.__subclasses__())
        return subs | {d for s in subs for d in _descendants(s)}

    imported = {c for c in _descendants(Factor) if c.__module__.startswith("quant.")}
    assert {_qualname(c) for c in imported} <= covered
