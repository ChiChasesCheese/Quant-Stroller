"""Unified research-artifact vault: factors, strategies, books — one addressable store.

The experiment ledger (``quant.experiment.ledger``) records gate *verdicts*; the vault
persists the *objects* behind them — mined factor values, strategy equity curves,
book equity + sleeve weights — each under ``<root>/<kind>/<id>/`` as parquet payloads
plus a ``meta.json``. The layout is plain files on purpose: query-able with pandas or
DuckDB, rsync-able between the laptop and fornax, and writable from the isolated
qlib_lab environment (which imports this module via the editable ``quant`` dependency)
without any qlib import flowing the other way.

Root resolution: explicit ``root=`` argument, else ``QUANT_ARTIFACTS_DIR``
(``settings().quant_artifacts_dir``, default ``<repo>/artifacts``, gitignored).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd

from quant.config import settings

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_FACTOR_COLS = ["datetime", "instrument", "value"]


def artifacts_root(root: Path | None = None) -> Path:
    return Path(root) if root is not None else settings().quant_artifacts_dir


def current_git_sha() -> str:
    """Best-effort short sha of the repo producing the artifact ('' outside a repo)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except OSError:
        return ""


def _utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class FactorMeta:
    """Identity + provenance + headline metrics of one mined factor."""

    factor_id: str
    name: str
    family: str = ""
    source: str = "native"  # "qlib" | "native" | ...
    universe: str = ""
    start: str = ""
    end: str = ""
    recipe: str = ""  # qlib expression, model description, or code pointer
    metrics: dict[str, float] = field(default_factory=dict)  # ic / icir / rank_ic ...
    qlib_recorder_id: str = ""
    git_sha: str = ""
    created_at: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class StrategyMeta:
    """One strategy-level result; links back to factors and the experiment ledger."""

    strategy_id: str
    name: str
    factor_ids: list[str] = field(default_factory=list)
    exp_id: str = ""  # quant.experiment ledger row, if gated
    market: str = ""
    metrics: dict[str, float] = field(default_factory=dict)  # sharpe / maxdd ...
    git_sha: str = ""
    created_at: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class BookMeta:
    """Portfolio/book-level result: a combination of strategies."""

    book_id: str
    name: str
    strategy_ids: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    git_sha: str = ""
    created_at: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


_M = TypeVar("_M", FactorMeta, StrategyMeta, BookMeta)


def _check_id(value: str, label: str) -> str:
    if not _ID_RE.match(value):
        raise ValueError(f"{label} must be path-safe ([A-Za-z0-9._-], no leading dot): {value!r}")
    return value


def _prepare_dir(root: Path | None, kind: str, obj_id: str, *, overwrite: bool) -> Path:
    out = artifacts_root(root) / kind / obj_id
    if out.exists():
        if not overwrite:
            raise FileExistsError(f"{out} exists; pass overwrite=True to replace it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    return out


def _stamp(meta: _M) -> _M:
    if not meta.created_at:
        meta.created_at = _utcnow()
    if not meta.git_sha:
        meta.git_sha = current_git_sha()
    return meta


def _write_meta(out: Path, meta: FactorMeta | StrategyMeta | BookMeta) -> None:
    (out / "meta.json").write_text(
        json.dumps(asdict(meta), indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )


def _read_meta(path: Path, cls: type[_M]) -> _M:
    raw = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in raw.items() if k in known})


def _list_kind(root: Path | None, kind: str, cls: type[_M], id_field: str) -> pd.DataFrame:
    base = artifacts_root(root) / kind
    rows = (
        [
            asdict(_read_meta(d, cls))
            for d in sorted(base.iterdir())
            if d.is_dir() and (d / "meta.json").is_file()
        ]
        if base.is_dir()
        else []
    )
    if not rows:
        return pd.DataFrame(columns=[f.name for f in fields(cls)])
    return pd.DataFrame(rows).sort_values(id_field).reset_index(drop=True)


# ---------------------------------------------------------------- factors


def save_factor(
    values: pd.DataFrame,
    meta: FactorMeta,
    *,
    root: Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Persist a factor as a long frame (datetime, instrument, value) + meta.json."""
    if list(values.columns) != _FACTOR_COLS:
        raise ValueError(
            f"factor values must have columns {_FACTOR_COLS}, got {list(values.columns)}"
        )
    _check_id(meta.factor_id, "factor_id")
    out = _prepare_dir(root, "factors", meta.factor_id, overwrite=overwrite)
    values.to_parquet(out / "values.parquet", index=False)
    _write_meta(out, _stamp(meta))
    return out


def load_factor(factor_id: str, *, root: Path | None = None) -> tuple[pd.DataFrame, FactorMeta]:
    path = artifacts_root(root) / "factors" / _check_id(factor_id, "factor_id")
    return pd.read_parquet(path / "values.parquet"), _read_meta(path, FactorMeta)


def load_factor_panel(factor_id: str, *, root: Path | None = None) -> pd.DataFrame:
    """The wide (dates x instruments) panel form the cross-section machinery consumes."""
    values, _ = load_factor(factor_id, root=root)
    return values.pivot(index="datetime", columns="instrument", values="value").rename_axis(
        index=None, columns=None
    )


def list_factors(*, root: Path | None = None) -> pd.DataFrame:
    return _list_kind(root, "factors", FactorMeta, "factor_id")


# ---------------------------------------------------------------- strategies


def save_strategy(
    equity: pd.Series,
    meta: StrategyMeta,
    *,
    root: Path | None = None,
    overwrite: bool = False,
) -> Path:
    _check_id(meta.strategy_id, "strategy_id")
    out = _prepare_dir(root, "strategies", meta.strategy_id, overwrite=overwrite)
    equity.rename("equity").to_frame().to_parquet(out / "equity.parquet")
    _write_meta(out, _stamp(meta))
    return out


def load_strategy(strategy_id: str, *, root: Path | None = None) -> tuple[pd.Series, StrategyMeta]:
    path = artifacts_root(root) / "strategies" / _check_id(strategy_id, "strategy_id")
    equity = pd.read_parquet(path / "equity.parquet")["equity"]
    return equity, _read_meta(path, StrategyMeta)


def list_strategies(*, root: Path | None = None) -> pd.DataFrame:
    return _list_kind(root, "strategies", StrategyMeta, "strategy_id")


# ---------------------------------------------------------------- books


def save_book(
    equity: pd.Series,
    meta: BookMeta,
    *,
    weights: pd.DataFrame | None = None,
    root: Path | None = None,
    overwrite: bool = False,
) -> Path:
    _check_id(meta.book_id, "book_id")
    out = _prepare_dir(root, "books", meta.book_id, overwrite=overwrite)
    equity.rename("equity").to_frame().to_parquet(out / "equity.parquet")
    if weights is not None:
        weights.to_parquet(out / "weights.parquet")
    _write_meta(out, _stamp(meta))
    return out


def load_book(
    book_id: str, *, root: Path | None = None
) -> tuple[pd.Series, pd.DataFrame | None, BookMeta]:
    path = artifacts_root(root) / "books" / _check_id(book_id, "book_id")
    equity = pd.read_parquet(path / "equity.parquet")["equity"]
    wpath = path / "weights.parquet"
    weights = pd.read_parquet(wpath) if wpath.is_file() else None
    return equity, weights, _read_meta(path, BookMeta)


def list_books(*, root: Path | None = None) -> pd.DataFrame:
    return _list_kind(root, "books", BookMeta, "book_id")
