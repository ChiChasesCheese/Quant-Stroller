"""Confirmed → papertrack → incubation return feed (qs-av1).

Closes the ops gap between dual-gate ``confirmed`` and Davey ``incubation_gate``
without inventing a fourth seal (no DryRunReady). Kuuy colloquial
"dry-run-ready" = confirmed + hung on papertrack (registry entry here);
``deployable`` still requires ``incubation.passed`` via
``promote(..., incubation_returns=)``.

Persistence contract matches :func:`quant.papertrack.track._persist`:
``<out_root>/<name>/equity.csv`` with columns ``ts, mark, equity, ret``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from quant.papertrack.track import DEFAULT_OUT_ROOT

if TYPE_CHECKING:
    from quant.experiment.decay_monitor import BookDecayInput

REGISTRY_NAME = "_confirmed.jsonl"


@dataclass(frozen=True)
class ConfirmedRegistration:
    """One dual-gate survivor hung on papertrack (ops state, not a seal)."""

    name: str
    decision_ts: pd.Timestamp


def _as_ts(value: pd.Timestamp | datetime | str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def _registry_path(out_root: Path) -> Path:
    return Path(out_root) / REGISTRY_NAME


def _book_dir(out_root: Path, name: str) -> Path:
    return Path(out_root) / name


def load_confirmed_registry(*, out_root: Path = DEFAULT_OUT_ROOT) -> list[ConfirmedRegistration]:
    """Read confirmed→papertrack registrations (first decision_ts wins per name)."""
    path = _registry_path(out_root)
    if not path.is_file():
        return []
    seen: dict[str, ConfirmedRegistration] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        name = str(row.get("name", "")).strip()
        if not name or name in seen:
            continue
        raw_ts = row.get("decision_ts")
        if raw_ts is None:
            continue
        seen[name] = ConfirmedRegistration(name=name, decision_ts=_as_ts(str(raw_ts)))
    return list(seen.values())


def register_confirmed(
    name: str,
    *,
    decision_ts: pd.Timestamp | datetime | str,
    out_root: Path = DEFAULT_OUT_ROOT,
) -> Path:
    """Hang a confirmed candidate on papertrack (kuuy dry-run-ready ops state).

    Idempotent on ``name``: the first ``decision_ts`` is kept so re-runs cannot
    reset the incubation clock. Does **not** create a DryRunReady seal.
    """
    root = Path(out_root)
    root.mkdir(parents=True, exist_ok=True)
    existing = {r.name: r for r in load_confirmed_registry(out_root=root)}
    if name in existing:
        return _registry_path(root)
    entry = {
        "name": name,
        "decision_ts": _as_ts(decision_ts).isoformat(),
        "confirmed": True,
    }
    with _registry_path(root).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    return _registry_path(root)


def write_paper_returns(
    name: str,
    returns: pd.Series,
    *,
    out_root: Path = DEFAULT_OUT_ROOT,
    mark: str = "close",
    initial_equity: float = 1_000_000.0,
) -> Path:
    """Persist a return series as papertrack ``equity.csv`` (hermetic / synthetic).

    Rewrites the equity leg in the same column layout as :func:`run_track` so
    :func:`feed_incubation_from_papertrack` can grow calendar days under a
    frozen clock without driving LiveEngine.
    """
    r = returns.dropna().sort_index()
    if r.empty:
        raise ValueError("write_paper_returns needs a non-empty return series")
    out = _book_dir(out_root, name)
    out.mkdir(parents=True, exist_ok=True)
    rets = r.astype(float)
    equity = float(initial_equity) * (1.0 + rets).cumprod()
    eq_df = pd.DataFrame(
        {
            "ts": [pd.Timestamp(ts).date().isoformat() for ts in rets.index],
            "mark": mark,
            "equity": equity.to_numpy(),
            "ret": rets.to_numpy(),
        }
    )
    path = out / "equity.csv"
    eq_df.to_csv(path, index=False)
    return path


def load_papertrack_returns(
    name: str,
    *,
    out_root: Path = DEFAULT_OUT_ROOT,
) -> pd.Series:
    """Load the full paper return stream from ``equity.csv`` (empty if missing)."""
    path = _book_dir(out_root, name) / "equity.csv"
    if not path.is_file():
        return pd.Series(dtype=float)
    df = pd.read_csv(path)
    if df.empty or "ret" not in df.columns or "ts" not in df.columns:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(df["ts"], utc=True)
    series = pd.Series(pd.to_numeric(df["ret"], errors="coerce").to_numpy(), index=idx, name="ret")
    return series.dropna().sort_index()


def feed_incubation_from_papertrack(
    name: str,
    since: pd.Timestamp | datetime | str,
    *,
    out_root: Path = DEFAULT_OUT_ROOT,
) -> pd.Series:
    """Post-decision paper returns for ``incubation_gate`` / ``promote(incubation_returns=)``.

    Slices ``equity.csv`` at ``since`` (inclusive). Missing track → empty Series
    (promote leaves ``deployable=False``).
    """
    full = load_papertrack_returns(name, out_root=out_root)
    if full.empty:
        return full
    decision = _as_ts(since)
    # Compare on UTC; equity dates are date-only → midnight UTC.
    return full.loc[full.index >= decision]


def incubation_returns_for_confirmed(
    *,
    out_root: Path = DEFAULT_OUT_ROOT,
    names: list[str] | None = None,
) -> dict[str, pd.Series]:
    """Build ``{name: post-decision returns}`` for registered confirmed books.

    Pass the result to ``promote(..., incubation_returns=...)``. Optional
    ``names`` filters the registry; unknown / empty tracks are omitted.
    """
    registered = load_confirmed_registry(out_root=out_root)
    if names is not None:
        want = set(names)
        registered = [r for r in registered if r.name in want]
    out: dict[str, pd.Series] = {}
    for reg in registered:
        series = feed_incubation_from_papertrack(reg.name, since=reg.decision_ts, out_root=out_root)
        if not series.empty:
            out[reg.name] = series
    return out


def book_decay_inputs_from_papertrack(
    *,
    out_root: Path = DEFAULT_OUT_ROOT,
) -> list[BookDecayInput]:
    """Build :class:`~quant.experiment.decay_monitor.BookDecayInput` list for daily patrol.

    Each registered confirmed book with a non-empty equity track becomes one
    input (``paper_returns`` = full track, ``decision_ts`` from registry) so
    ``evaluate_promoted_decay`` / DecayMonitor incubation fields stay wired.
    """
    # Local import keeps papertrack free of a hard decay_monitor cycle at import time.
    from quant.experiment.decay_monitor import BookDecayInput

    inputs: list[BookDecayInput] = []
    for reg in load_confirmed_registry(out_root=out_root):
        full = load_papertrack_returns(reg.name, out_root=out_root)
        if full.empty:
            continue
        inputs.append(
            BookDecayInput(
                book_id=reg.name,
                paper_returns=full,
                decision_ts=reg.decision_ts,
            )
        )
    return inputs
