"""Alpha-Jungle operator DSL — evaluate LLM-emitted formulaic alphas from the AAAI2026 paper.

Source: Shi et al., *Navigating the Alpha Jungle: An LLM-Powered MCTS Framework for
Formulaic Alpha Factor Mining* (AAAI 2026, arXiv:2505.11122). The paper's search loop
(LLM proposes a formula string -> MCTS explores -> backtest scores it -> Frequent Subtree
Avoidance de-duplicates) needs two halves: a **generator** (the expensive GPT-4.1/MCTS
part, out of scope here — no code was released) and an **evaluator** that turns a formula
STRING into a factor panel so it can be backtested. This module is that evaluator, plus the
paper's own operator vocabulary and the six worked alphas from its "Effective Alpha
Repository" figure. It is the reusable, gate-able half: hand it a formula string (from the
paper, from an LLM, or hand-written) and it returns a `(dates x tickers)` factor panel that
drops straight into `panel_signal` -> `run_experiment`.

Design mirrors :mod:`quant.alpha.formulaic` (the OHLCV-Python-expression compiler): parse
with ``ast`` in expression-only mode, validate against an allowlist, then ``eval`` against a
namespace of operator callables. The paper's grammar is *simpler and safer* than raw pandas —
every function is one of a fixed, strictly-causal operator set (no ``shift(-k)`` lookahead is
even expressible), so the gate here is: only allowlisted ``Cap(...)`` calls, only the declared
data fields, numeric literals, and ``+ - * /``. Nothing else parses.

Operators reuse :mod:`quant.alpha.operators` (the shared Alpha101/Alpha191 substrate) so the
causality guarantee is identical: cross-sectional ops read the current row only; time-series
ops roll over the trailing window only. ``vwap`` is not in a bare OHLCV bundle, so
:func:`with_vwap` supplies the standard typical-price proxy ``(high+low+close)/3`` when a true
volume-weighted series is unavailable.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any, TypeAlias

import numpy as np
import pandas as pd

from quant.alpha import operators as ops

Panel: TypeAlias = pd.DataFrame

# The data fields a formula may reference. ``open_`` is offered as an alias because our
# research panels rename ``open`` -> ``open_`` (it is a Python builtin); the paper writes
# lowercase field names, so both resolve to the same panel.
DATA_FIELDS = ("open", "open_", "high", "low", "close", "volume", "vwap", "amount")


# --------------------------------------------------------------------- operators
# Paper vocabulary (Appendix E / the "Effective Alpha Repository" figure). Capitalized
# names match the paper; each maps a panel (+ integer window) to a same-shaped panel.
def _rank(x: Panel, *_: Any) -> Panel:
    """Cross-sectional percentile rank within each date (paper's ``Rank``)."""
    return ops.rank(x)


def _corr(x: Panel, y: Panel, d: int) -> Panel:
    return ops.correlation(x, y, int(d))


def _cov(x: Panel, y: Panel, d: int) -> Panel:
    return ops.covariance(x, y, int(d))


# name -> callable. Every entry is strictly causal (past-only). Windowed ops take an int
# second arg; unary ops ignore extras. This dict IS the allowlist — the validator refuses
# any call whose function name is not a key here.
OPERATORS: dict[str, Callable[..., Panel]] = {
    # time-series aggregations over a trailing window
    "Ma": lambda x, d: ops.ts_mean(x, int(d)),
    "Mean": lambda x, d: ops.ts_mean(x, int(d)),
    "Std": lambda x, d: ops.stddev(x, int(d)),
    "Sum": lambda x, d: ops.ts_sum(x, int(d)),
    "Min": lambda x, d: ops.ts_min(x, int(d)),
    "Max": lambda x, d: ops.ts_max(x, int(d)),
    "Prod": lambda x, d: ops.product(x, int(d)),
    "Skew": lambda x, d: ops.skew(x, int(d)),
    "Kurt": lambda x, d: ops.kurt(x, int(d)),
    "Zscore": lambda x, d: ops.ts_zscore(x, int(d)),
    "TsRank": lambda x, d: ops.ts_rank(x, int(d)),
    "ArgMax": lambda x, d: ops.ts_argmax(x, int(d)),
    "ArgMin": lambda x, d: ops.ts_argmin(x, int(d)),
    "Delay": lambda x, d: ops.delay(x, int(d)),
    "Diff": lambda x, d: ops.delta(x, int(d)),
    "Pct": lambda x, d: ops.pct(x, int(d)),
    "DecayLinear": lambda x, d: ops.decay_linear(x, int(d)),
    # binary time-series
    "Corr": _corr,
    "Cov": _cov,
    # cross-sectional / element-wise unary
    "Rank": _rank,
    "Log": ops.log,
    "Sign": lambda x, *_: np.sign(x),
    "Abs": lambda x, *_: x.abs(),
    "Tanh": lambda x, *_: np.tanh(x),
    "Sin": lambda x, *_: np.sin(x),
    "Cos": lambda x, *_: np.cos(x),
    # stair-step guards: make a slow (quarterly-updated) panel usable in time-series ops
    "DaysSince": lambda x, *_: ops.days_since_change(x),
    "OnUpdate": lambda x, *_: ops.on_update(x),
}


class AlphaJungleError(ValueError):
    """Raised when a formula is malformed or references something outside the allowlist."""


_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_ALLOWED_UNARYOPS = (ast.UAdd, ast.USub)

# The default allowlist when no bundle is in hand — the historical OHLCV vocabulary. Used by
# the proposer's grammar check (:func:`proposer._parse_check`), which validates a formula's
# *shape* before any bundle exists; :func:`evaluate` overrides it with the real bundle keys.
_DEFAULT_FIELDS = frozenset(DATA_FIELDS)


def _validate(tree: ast.AST, allowed_fields: frozenset[str] = _DEFAULT_FIELDS) -> None:
    """Refuse anything outside {allowlisted Cap(...) calls, ``allowed_fields``, numeric
    literals, + - * / **, unary +/-}. No attributes, no subscripts, no unknown names, no
    statements.

    ``allowed_fields`` is the set of data-field names a formula may reference — the keys of
    the actual bundle it will run against (see :func:`evaluate`), NOT a hardcoded tuple. An
    OHLCV-only bundle yields exactly the historical ``DATA_FIELDS``; a cross-modal bundle
    additionally admits its fundamental / short / macro panels by name. A field absent from
    the bundle still fails loud here, so a formula can never read data we did not supply."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in OPERATORS:
                name = getattr(node.func, "id", type(node.func).__name__)
                raise AlphaJungleError(f"unknown operator {name!r}")
            if node.keywords:
                raise AlphaJungleError("keyword arguments are not allowed in formulas")
        elif isinstance(node, ast.Name):
            if node.id not in allowed_fields and node.id not in OPERATORS:
                raise AlphaJungleError(f"unknown name {node.id!r} (not a data field or operator)")
        elif isinstance(node, ast.BinOp):
            if not isinstance(node.op, _ALLOWED_BINOPS):
                raise AlphaJungleError(f"operator {type(node.op).__name__} not allowed")
        elif isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, _ALLOWED_UNARYOPS):
                raise AlphaJungleError(f"unary {type(node.op).__name__} not allowed")
        elif isinstance(node, (ast.Expression, ast.Load, ast.Constant)):
            continue
        elif isinstance(node, (ast.operator, ast.unaryop)):
            # BinOp/UnaryOp already validated the op class; walk also yields the op nodes.
            continue
        elif isinstance(node, ast.Attribute):
            raise AlphaJungleError("attribute access is not allowed in formulas")
        elif isinstance(node, ast.Subscript):
            raise AlphaJungleError("subscripting is not allowed in formulas")
        else:
            # Catch-all: Compare, IfExp, Lambda, List, Dict, Await, … never silently pass.
            raise AlphaJungleError(f"unsupported syntax: {type(node).__name__}")


def with_vwap(panels: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Return a copy of ``panels`` guaranteed to carry a ``vwap`` panel.

    Prefers a true volume-weighted price if the bundle already has ``vwap`` or an
    ``amount``/turnover panel (``amount/volume``); otherwise falls back to the standard
    typical-price proxy ``(high+low+close)/3``. Also mirrors ``open`` <-> ``open_`` so a
    formula can spell the open either way."""
    out = dict(panels)
    if "open" in out and "open_" not in out:
        out["open_"] = out["open"]
    elif "open_" in out and "open" not in out:
        out["open"] = out["open_"]
    if "vwap" not in out or out["vwap"] is None:
        if "amount" in out and "volume" in out:
            vol = out["volume"].replace(0.0, np.nan)
            out["vwap"] = out["amount"] / vol
        elif all(k in out for k in ("high", "low", "close")):
            out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out


def evaluate(formula: str, panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Compile and evaluate one Alpha-Jungle formula string against OHLCV(+vwap) panels.

    ``panels`` is a ``{field: (dates x tickers) DataFrame}`` bundle; :func:`with_vwap` is
    applied so ``vwap`` is always available. The formula may reference any field the bundle
    carries — OHLCV, or cross-modal panels (fundamentals / short interest / macro) supplied
    by a provider — so the allowlist is the bundle's own keys, resolved *before* validation.
    Returns a same-shaped factor panel where a higher value is the more-bullish name. Raises
    :class:`AlphaJungleError` on a malformed or non-allowlisted formula, so an LLM-emitted
    string is validated before it can run."""
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise AlphaJungleError(f"not a valid expression: {exc}") from exc

    resolved = with_vwap(panels)
    _validate(tree, frozenset(resolved))
    code = compile(tree, "<alpha-jungle>", "eval")

    namespace: dict[str, Any] = dict(resolved)
    namespace.update(OPERATORS)
    namespace["__builtins__"] = {}
    try:
        out = eval(code, namespace)  # AST-validated allowlist, empty builtins
    except NameError as exc:
        raise AlphaJungleError(f"unknown name in formula: {exc}") from exc
    if np.isscalar(out):
        raise AlphaJungleError("formula reduced to a scalar; expected a panel")
    return pd.DataFrame(out)


# ------------------------------------------------------------------- seed alphas
# The six worked alphas from the paper's "Effective Alpha Repository" figure (arXiv:2505.11122,
# Section 3). These are alphas the framework *mined* on CSI300/CSI1000 — reproduced verbatim as
# the paper's own concrete, interpretable output. Alpha 3's printed form is ambiguous in the
# figure (a trailing window with no wrapping operator); it is encoded here as the unambiguous
# ratio Ma(...)/Std(...), noted below.
ALPHA_JUNGLE_SEEDS: dict[str, str] = {
    # 1: short-horizon dislocation of close-from-vwap vs. vwap's own volatility.
    "aj_vwap_disloc": "Std(close - vwap, 25) / Std(vwap, 40)",
    # 2: smoothed price*volume momentum plus the skew of the close-vwap gap.
    "aj_pv_mom_skew": "Ma(Pct(close, 20) * Pct(volume, 20), 15) + Skew(close - vwap, 30)",
    # 3: price*volume momentum normalized by return dispersion (figure form disambiguated).
    "aj_pv_mom_norm": "Ma(Pct(close, 10) * Pct(volume, 10), 10) / Std(Pct(close, 10), 15)",
    # 4: 20d return scaled by relative (average / current) volume.
    "aj_ret_relvol": "Pct(close, 20) * Ma(volume, 30) / volume",
    # 5: vwap-return volatility scaled down by traded volume (figure form, verbatim).
    "aj_vwapvol_relvol": "Std(Pct(vwap, 20), 25) / Sum(volume, 40) / volume",
    # 6: z-scored (smoothed close-vwap gap / close volatility).
    "aj_vwapgap_z": "Zscore(Ma(close - vwap, 30) / Std(close, 30), 30)",
}


def seed_factor(name: str, panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Evaluate one named paper-seed alpha (see :data:`ALPHA_JUNGLE_SEEDS`)."""
    if name not in ALPHA_JUNGLE_SEEDS:
        raise KeyError(f"{name!r} is not a seed alpha; known: {sorted(ALPHA_JUNGLE_SEEDS)}")
    return evaluate(ALPHA_JUNGLE_SEEDS[name], panels)
