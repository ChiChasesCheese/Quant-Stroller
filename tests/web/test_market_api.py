"""Spec for the market report endpoints — SMA backtest + data-health audit.

Both read the committed baseline (offline, no network) — mirrors the Streamlit
``tab_market`` block in ``src/quant/app/dashboard.py``: vectorized SMA-crossover
research backtest (``quant.reports.sma_backtest``) and the store-wide health audit
(``quant.reports.data_health_table``).
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_backtest_endpoint_returns_equity_and_summary() -> None:
    resp = _client().get(
        "/api/reports/market/backtest",
        params={"symbol": "us.stock.AAPL", "fast": 20, "slow": 50},
    )

    assert resp.status_code == 200
    body = resp.json()

    assert "equity" in body["equity"]["series"]
    assert len(body["equity"]["index"]) > 0
    assert len(body["equity"]["index"]) == len(body["equity"]["series"]["equity"])

    summary = body["summary"]
    assert isinstance(summary["sharpe"], (int, float))
    assert summary["max_drawdown"] <= 0


def test_backtest_endpoint_422_when_fast_gte_slow() -> None:
    resp = _client().get(
        "/api/reports/market/backtest",
        params={"symbol": "us.stock.AAPL", "fast": 50, "slow": 20},
    )
    assert resp.status_code == 422

    resp_eq = _client().get(
        "/api/reports/market/backtest",
        params={"symbol": "us.stock.AAPL", "fast": 20, "slow": 20},
    )
    assert resp_eq.status_code == 422


def test_backtest_endpoint_404_unknown_symbol() -> None:
    resp = _client().get(
        "/api/reports/market/backtest",
        params={"symbol": "us.stock.__NOPE__", "fast": 20, "slow": 50},
    )
    assert resp.status_code == 404


def test_backtest_endpoint_422_on_invalid_symbol() -> None:
    """Malformed Symbol.parse input must 422 before the store is touched."""
    resp = _client().get(
        "/api/reports/market/backtest",
        params={"symbol": "not-a-symbol", "fast": 20, "slow": 50},
    )
    assert resp.status_code == 422
    assert "Invalid symbol" in resp.json()["detail"]


def test_health_endpoint_returns_verdict_table() -> None:
    resp = _client().get("/api/reports/market/health")

    assert resp.status_code == 200
    body = resp.json()

    assert "verdict" in body["table"]["columns"]
    assert len(body["table"]["rows"]) > 0
    assert body["n_ok"] >= 0
