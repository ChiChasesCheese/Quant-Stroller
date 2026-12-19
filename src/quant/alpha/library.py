"""Unified factor library — the full public alpha zoos behind ONE spec/registry format.

Breadth over depth, reuse-first: the 101 WorldQuant formulas (Kakushadze 2016, arXiv:1601.00991) and the
191 GTJA formulas (Guotai Junan 2017) come from the community **ta_cn** package (wukan1986,
MIT, pip-installable) — we do NOT re-transcribe them. This module wraps every formula in a
:class:`FactorSpec` carrying its attribution tag (source library + paper + license), required
inputs and family, plus a bulk ``compute_library`` that runs any subset on our wide OHLCV
bundle (ta_cn's formulas bind to long format; the wide<->long shim lives here).

Specs whose inputs we cannot supply (industry / cap / benchmark / FF factors) are skipped and
reported, not silently dropped. Install: ``uv sync --extra alphas`` (needs TA-Lib, numba).
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TypeAlias

import numpy as np
import pandas as pd

Panel: TypeAlias = pd.DataFrame
Bundle: TypeAlias = dict[str, pd.DataFrame]

_TA_CN_TAG = "ta_cn 0.5.x (wukan1986, MIT)"
_A101_SRC = f"{_TA_CN_TAG} / Kakushadze 2016 arXiv:1601.00991"
_A191_SRC = f"{_TA_CN_TAG} / GTJA 2017, Multi-factor stock selection from short-horizon price-volume features"


@dataclass(frozen=True)
class FactorSpec:
    """One public alpha formula + its provenance tag — the unified format."""

    name: str  # e.g. "wq101_alpha_003"
    fn: Callable[..., pd.Series]
    inputs: tuple[str, ...]  # raw parameter names the formula asks for
    family: str  # "alpha101" | "alpha191"
    source: str  # attribution: implementation + paper
    license: str  # implementation license
    formula: str  # human-readable formula from the docstring


def _specs_from(mod: object, prefix: str, family: str, source: str) -> dict[str, FactorSpec]:
    out: dict[str, FactorSpec] = {}
    for n in sorted(dir(mod)):
        if not n.startswith("alpha_"):
            continue
        fn = getattr(mod, n)
        params = tuple(
            p.name for p in inspect.signature(fn).parameters.values() if p.kind is not p.VAR_KEYWORD
        )
        doc = (inspect.getdoc(fn) or "").splitlines()
        out[f"{prefix}_{n}"] = FactorSpec(
            name=f"{prefix}_{n}",
            fn=fn,
            inputs=params,
            family=family,
            source=source,
            license="MIT",
            formula=doc[0] if doc else "",
        )
    return out


def load_alpha101() -> dict[str, FactorSpec]:
    """All 101 WorldQuant formulas as tagged specs (via ta_cn; needs the ``alphas`` extra)."""
    try:
        import ta_cn.alphas.alpha101 as a101
    except ImportError as e:  # pragma: no cover - env guard
        raise ImportError(
            "Alpha101 needs the community ta_cn package: uv sync --extra alphas"
        ) from e
    return _specs_from(a101, "wq101", "alpha101", _A101_SRC)


def load_alpha191() -> dict[str, FactorSpec]:
    """All 191 GTJA formulas as tagged specs (via ta_cn; needs the ``alphas`` extra)."""
    try:
        import ta_cn.alphas.alpha191 as a191
    except ImportError as e:  # pragma: no cover - env guard
        raise ImportError(
            "Alpha191 needs the community ta_cn package: uv sync --extra alphas"
        ) from e
    return _specs_from(a191, "gtja191", "alpha191", _A191_SRC)


_TA_SRC = "ta 0.11.x (bukosabino, MIT) — classic technical indicators, pure pandas"
_TA_RAW_INPUTS = frozenset({"open", "high", "low", "close", "volume"})


def load_ta() -> dict[str, FactorSpec]:
    """The community ``ta`` indicator zoo as tagged specs (needs the ``alphas`` extra).

    Enumerated programmatically from ta's momentum/trend/volatility/volume function
    APIs — a function qualifies when every *required* parameter is a raw OHLCV series
    (windows etc. keep their defaults), so every spec is computable from our bundle."""
    try:
        import ta.momentum
        import ta.trend
        import ta.volatility
        import ta.volume
    except ImportError as e:  # pragma: no cover - env guard
        raise ImportError(
            "ta indicators need the community ta package: uv sync --extra alphas"
        ) from e
    modules = {
        "ta_momentum": ta.momentum,
        "ta_trend": ta.trend,
        "ta_volatility": ta.volatility,
        "ta_volume": ta.volume,
    }
    out: dict[str, FactorSpec] = {}
    for family, mod in modules.items():
        for n, fn in sorted(vars(mod).items()):
            if n.startswith("_") or not inspect.isfunction(fn) or fn.__module__ != mod.__name__:
                continue
            params = inspect.signature(fn).parameters.values()
            required = tuple(p.name for p in params if p.default is p.empty)
            if not required or not set(required) <= _TA_RAW_INPUTS:
                continue
            doc = (inspect.getdoc(fn) or "").splitlines()
            name = f"{family}_{n}"
            out[name] = FactorSpec(
                name=name,
                fn=fn,
                inputs=required,
                family=family,
                source=_TA_SRC,
                license="MIT",
                formula=doc[0] if doc else "",
            )
    return out


_TSFRESH_SRC = "tsfresh 0.20+ (Blue Yonder, MIT) — windowed statistical feature calculators"
_TSFRESH_WINDOW = 126


def _tsfresh_rolling(
    calc: Callable[..., float], params: dict[str, object] | None, window: int
) -> Callable[[pd.Series], pd.Series]:
    kwargs = dict(params) if params else {}

    def fn(close: pd.Series) -> pd.Series:
        return close.rolling(window).apply(lambda a: float(calc(a, **kwargs)), raw=True)

    return fn


def load_tsfresh(window: int = _TSFRESH_WINDOW) -> dict[str, FactorSpec]:
    """tsfresh's *simple* (scalar-returning) calculators as rolling-window factor specs.

    Enumerates ComprehensiveFCParameters (calculator x parameter grid); each spec's
    ``fn`` is ``close.rolling(window).apply(calculator)`` — a real causal transform,
    slow but computable through :func:`compute_ta`'s per-column path. Combiner
    (multi-output) calculators are excluded by construction."""
    try:
        from tsfresh.feature_extraction import feature_calculators as fc
        from tsfresh.feature_extraction.settings import ComprehensiveFCParameters
    except ImportError as e:  # pragma: no cover - env guard
        raise ImportError(
            "tsfresh features need the tsfresh package: uv sync --extra alphas"
        ) from e

    out: dict[str, FactorSpec] = {}
    for calc_name, grid in sorted(ComprehensiveFCParameters().items()):
        calc = getattr(fc, calc_name, None)
        if calc is None or getattr(calc, "fctype", "simple") != "simple":
            continue
        for params in grid if grid else [None]:
            suffix = (
                ""
                if params is None
                else "__" + "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
            )
            name = f"tsfresh_{calc_name}{suffix}"
            out[name] = FactorSpec(
                name=name,
                fn=_tsfresh_rolling(calc, params, window),
                inputs=("close",),
                family="tsfresh",
                source=_TSFRESH_SRC,
                license="MIT",
                formula=f"close.rolling({window}).apply({calc_name}, {params or {}})",
            )
    return out


def compute_ta(
    specs: dict[str, FactorSpec], bundle: Bundle
) -> tuple[dict[str, Panel], dict[str, str]]:
    """Run ta specs column-by-column over a wide OHLCV bundle (ta's API is per-symbol
    Series -> Series, unlike ta_cn's long format). Failures are reported per spec,
    never raised — mirroring :func:`compute_library`'s skipped contract."""
    feats: dict[str, Panel] = {}
    skipped: dict[str, str] = {}
    codes = list(bundle["close"].columns)
    for name, spec in specs.items():
        try:
            cols = {c: spec.fn(**{p: bundle[p][c] for p in spec.inputs}) for c in codes}
            panel = pd.DataFrame(cols, index=bundle["close"].index)
            feats[name] = panel.replace([np.inf, -np.inf], np.nan)
        except Exception as e:
            skipped[name] = f"{type(e).__name__}: {e}"
    return feats, skipped


# ------------------------------------------------------------------ input plumbing
def _to_long(df: Panel) -> pd.Series:
    s = df.stack()
    s.index.names = ["date", "asset"]
    return s


def _derived(bundle: Bundle) -> dict[str, Panel]:
    """Wide inputs we can supply: OHLCV + vwap + returns + amount + adv{N}."""
    close, volume = bundle["close"], bundle["volume"]
    out: dict[str, Panel] = {k: v for k, v in bundle.items()}
    out.setdefault("vwap", (bundle["high"] + bundle["low"] + close) / 3.0)
    out.setdefault("returns", close.pct_change(fill_method=None))
    out.setdefault("amount", close * volume)
    return out


def _resolve(param: str, wide: dict[str, Panel]) -> Panel | None:
    """Map a formula parameter name to a wide panel (case-insensitive + aliases + adv{N})."""
    p = param.lower()
    if p in wide:
        return wide[p]
    if p == "ret":
        return wide["returns"]
    if p.startswith("adv") and p[3:].isdigit():
        return wide["amount"].rolling(int(p[3:])).mean()
    return None  # industry / cap / benchmark / MKT / SMB / HML / DTM / DBM — unavailable


def _eval_spec(
    spec: FactorSpec,
    kwargs: dict[str, pd.Series],
    *,
    skip_errors: bool,
) -> tuple[str, Panel | None, str | None]:
    """Evaluate one FactorSpec against pre-stacked long inputs (picklable for joblib)."""
    try:
        res = spec.fn(**kwargs)
        panel = res.unstack() if isinstance(res, pd.Series) else pd.DataFrame(res)
        return spec.name, panel.replace([np.inf, -np.inf], np.nan), None
    except Exception as e:
        if not skip_errors:
            raise
        return spec.name, None, f"{type(e).__name__}: {e}"


def compute_library(
    specs: Iterable[FactorSpec] | dict[str, FactorSpec],
    bundle: Bundle,
    *,
    skip_errors: bool = True,
    n_jobs: int = 1,
) -> tuple[dict[str, Panel], dict[str, str]]:
    """Run every computable spec on a wide OHLCV bundle.

    Returns ``(features, skipped)``: feature panels keyed by spec name, and the specs that
    could not run mapped to the reason (missing input / formula error) — reported, never
    silently dropped. Inputs are stacked to ta_cn's long format once per distinct key and
    reused across formulas.

    ``n_jobs > 1`` evaluates specs in parallel PROCESSES (ta_cn formulas are CPU-bound).
    Long inputs are built once in the parent then shared; feature panels must be
    bit-identical to ``n_jobs=1`` (pinned by test)."""
    if isinstance(specs, dict):
        specs = list(specs.values())
    wide = _derived(bundle)
    long_cache: dict[str, pd.Series] = {}
    feats: dict[str, Panel] = {}
    skipped: dict[str, str] = {}

    def _long(param: str) -> pd.Series | None:
        if param in long_cache:
            return long_cache[param]
        panel = _resolve(param, wide)
        if panel is None:
            return None
        long_cache[param] = _to_long(panel)
        return long_cache[param]

    ready: list[tuple[FactorSpec, dict[str, pd.Series]]] = []
    for spec in specs:
        kwargs: dict[str, pd.Series] = {}
        missing = None
        for p in spec.inputs:
            s = _long(p)
            if s is None:
                missing = p
                break
            kwargs[p] = s
        if missing is not None:
            skipped[spec.name] = f"missing input: {missing}"
            continue
        ready.append((spec, kwargs))

    if not ready:
        return feats, skipped

    if n_jobs == 1:
        results = [_eval_spec(spec, kwargs, skip_errors=skip_errors) for spec, kwargs in ready]
    else:
        from joblib import Parallel, delayed

        results = Parallel(n_jobs=n_jobs, backend="loky")(
            delayed(_eval_spec)(spec, kwargs, skip_errors=skip_errors) for spec, kwargs in ready
        )

    for name, panel, err in results:
        if err is not None:
            skipped[name] = err
        elif panel is not None:
            feats[name] = panel
    return feats, skipped


# Process-local FactorSpec registry so zoo_alphas / parallel run_queue workers / hermetic
# tests can inject specs without re-loading ta_cn. Lives in alpha (signal tier) so sources
# can seed without importing experiment (import-linter spine).
class _LibraryRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, object] | None = None

    def get(self) -> dict[str, object] | None:
        return self._specs

    def set(self, specs: dict[str, object] | None) -> None:
        self._specs = specs


_LIBRARY_REGISTRY = _LibraryRegistry()


def set_library_registry(specs: dict[str, object] | None) -> None:
    """Seed / clear the process-local FactorSpec registry (tests + zoo battery)."""
    _LIBRARY_REGISTRY.set(specs)


def get_library_registry() -> dict[str, object] | None:
    """Return the process-local FactorSpec registry, or None if unset."""
    return _LIBRARY_REGISTRY.get()
