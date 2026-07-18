"""Coverage / discovery probe — offline-friendly when a snapshot is injected."""

from __future__ import annotations

from typing import Any


def coverage_report(
    *,
    providers: dict[str, list[str]] | None = None,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a JSON-serializable modality x provider coverage summary.

    If ``snapshot`` is provided (tests / offline), it is returned as-is after a
    light normalize. Otherwise attempts ``obb.coverage.providers`` via
    :func:`require_openbb`.
    """
    if snapshot is not None:
        return {
            "source": "snapshot",
            "providers": snapshot.get("providers", snapshot),
            "n_providers": len(snapshot.get("providers", snapshot)),
        }
    if providers is not None:
        return {"source": "injected", "providers": providers, "n_providers": len(providers)}
    from quant.data.openbb.client import require_openbb

    obb = require_openbb()
    cov = getattr(obb, "coverage", None)
    raw = getattr(cov, "providers", None) if cov is not None else None
    if callable(raw):
        raw = raw()
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raw = {"_": list(raw)}
    return {"source": "openbb", "providers": raw, "n_providers": len(raw)}
