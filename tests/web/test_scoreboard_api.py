"""Spec for the scoreboard report endpoint — offline via TestClient, committed ledger+vault.

Stack discipline (CONTEXT.md / ADR-0001): the scoreboard DataFrame's first column is
``stack`` in {alpha, overlay, book} — this is the whole point of the tab. A regression
that flattens the stack column (or drops it) would let an overlay's PASS read as an alpha,
which is exactly the 2026-07-07 scoreboard-conflation incident this endpoint guards against.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_scoreboard_endpoint_returns_stack_segmented_table() -> None:
    resp = _client().get("/api/reports/scoreboard")

    assert resp.status_code == 200
    body = resp.json()

    sb = body["scoreboard"]
    assert sb["columns"][0] == "stack"
    stack_idx = sb["columns"].index("stack")
    stacks = {row[stack_idx] for row in sb["rows"]}
    assert stacks <= {"alpha", "overlay", "book"}

    counts = body["counts"]
    assert counts["families"] >= 1
    assert counts["runs"] >= counts["families"]
    assert counts["passes"] <= counts["families"]

    assert isinstance(body["staged_report_md"], str)
    assert len(body["staged_report_md"]) > 0

    assert "columns" in body["vault_factors"]
    assert "columns" in body["vault_strategies"]
    assert "index" in body["vault_curves"] and "series" in body["vault_curves"]


def test_scoreboard_endpoint_empty_ledger_is_safe_200(tmp_path: object) -> None:
    """A missing ledger/vault must degrade to empty structures, never a 500."""
    import quant.web.routers.scoreboard as scoreboard_router

    original_ledger_root = scoreboard_router._LEDGER_ROOT
    original_vault_root = scoreboard_router._VAULT_ROOT
    scoreboard_router._LEDGER_ROOT = tmp_path / "no-such-ledger"  # type: ignore[assignment]
    scoreboard_router._VAULT_ROOT = tmp_path / "no-such-vault"  # type: ignore[assignment]
    try:
        resp = _client().get("/api/reports/scoreboard")
    finally:
        scoreboard_router._LEDGER_ROOT = original_ledger_root
        scoreboard_router._VAULT_ROOT = original_vault_root

    assert resp.status_code == 200
    body = resp.json()
    assert body["scoreboard"] == {"columns": [], "rows": []}
    assert body["counts"] == {"runs": 0, "families": 0, "passes": 0}
    assert body["staged_report_md"] == ""
    assert body["vault_curves"] == {"index": [], "series": {}}


def test_scoreboard_vault_failures_degrade_to_empty(tmp_path: object, monkeypatch: object) -> None:
    """Corrupt vault helpers must empty vault payloads, never 500."""
    import quant.web.routers.scoreboard as scoreboard_router

    original_ledger_root = scoreboard_router._LEDGER_ROOT
    original_vault_root = scoreboard_router._VAULT_ROOT
    scoreboard_router._LEDGER_ROOT = tmp_path / "no-such-ledger"  # type: ignore[assignment]
    scoreboard_router._VAULT_ROOT = tmp_path / "no-such-vault"  # type: ignore[assignment]

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("vault boom")

    monkeypatch.setattr(scoreboard_router, "vault_factor_table", _boom)  # type: ignore[attr-defined]
    monkeypatch.setattr(scoreboard_router, "vault_strategy_table", _boom)  # type: ignore[attr-defined]
    monkeypatch.setattr(scoreboard_router, "vault_equity_curves", _boom)  # type: ignore[attr-defined]
    try:
        resp = _client().get("/api/reports/scoreboard")
    finally:
        scoreboard_router._LEDGER_ROOT = original_ledger_root
        scoreboard_router._VAULT_ROOT = original_vault_root

    assert resp.status_code == 200
    body = resp.json()
    assert body["vault_factors"] == {"columns": [], "rows": []}
    assert body["vault_strategies"] == {"columns": [], "rows": []}
    assert body["vault_curves"] == {"index": [], "series": {}}
