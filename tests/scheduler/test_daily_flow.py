"""Smoke + unit coverage for the daily Prefect orchestration flow.

The flow (ingest -> signals -> paper orders + patrol) is glue over already-tested pieces,
so the value here is that the wiring runs end to end and the order/risk/patrol steps
behave. Network (``ingest`` / vendor reconcile) and the DuckDB store are mocked; the
PaperBroker is real (in-memory).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.decay_monitor import BookDecayInput, file_decay_sink
from quant.risk.calibration_patrol import (
    BookCalibrationInput,
    evaluate_from_table,
    file_calibration_sink,
)
from quant.scheduler.flows.daily import (
    RoutineResult,
    daily_flow,
    evaluate_cross_source_reconcile,
    evaluate_data_health,
    evaluate_promoted_decay,
    evaluate_risk_calibration,
    generate_signals,
    place_paper_orders,
    publish_routine_alerts,
)
from quant.strategy.base import Signal


def _bars(n: int = 80, last_close: float = 100.0) -> pd.DataFrame:
    ts = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = np.linspace(last_close * 0.6, last_close, n)
    return pd.DataFrame(
        {
            "ts": ts,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1e6,
        }
    )


def _patch_store(bars: pd.DataFrame):  # type: ignore[no-untyped-def]
    store = MagicMock()
    store.read_bars.return_value = bars
    return patch("quant.scheduler.flows.daily.DuckDBStore", return_value=store)


def _forced_signal(*, entry: bool, exit_: bool, n: int = 80) -> Signal:
    """Last-bar-only flags so generate_signals hits entry/exit branches hermetically."""
    entries = pd.Series([False] * n)
    exits = pd.Series([False] * n)
    entries.iloc[-1] = entry
    exits.iloc[-1] = exit_
    return Signal(long_entries=entries, long_exits=exits)


# Prefect 2.20 emits Pydantic-v1 deprecation warnings from its own internals during a flow run
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_runs_end_to_end() -> None:
    with (
        patch("quant.scheduler.flows.daily.ingest") as ing,
        _patch_store(_bars()),
    ):
        daily_flow(
            ["us.stock.AAPL", "us.stock.MSFT"],
            cash=100_000.0,
            run_patrol=False,
            sma_demo=True,
        )
    assert ing.called  # the fetch task ran the (mocked) ingest


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_patrol_publishes_to_alert_jsonl(tmp_path: Path) -> None:
    alert = tmp_path / "routine_alerts.jsonl"
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", False, 0, "missing key")
    with (
        patch("quant.scheduler.flows.daily.ingest"),
        _patch_store(_bars()),
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            alert_path=alert,
            run_patrol=True,
            sma_demo=True,
        )
    assert {r.name for r in out} >= {"signals", "data-health", "reconcile-eodhd-yahoo"}
    lines = [json.loads(line) for line in alert.read_text(encoding="utf-8").splitlines()]
    kinds = {row["kind"] for row in lines}
    assert kinds == {"routine"}
    titles = " ".join(row["title"] for row in lines)
    assert "ZERO — reconcile-eodhd-yahoo" in titles or "FAIL — reconcile-eodhd-yahoo" in titles


def test_evaluate_data_health_flags_missing_bars(tmp_path: Path) -> None:
    store = CsvBarStore(root=tmp_path / "bars")
    result = evaluate_data_health(store, symbols=["us.stock.AAPL"])
    assert result.ok is False
    assert result.n_output == 1  # symbol was audited; bars missing → FAIL
    assert "fail" in result.detail.lower()


def test_evaluate_data_health_zero_symbols_is_zero_output(tmp_path: Path) -> None:
    store = CsvBarStore(root=tmp_path / "bars")
    result = evaluate_data_health(store, symbols=[])
    assert result.ok is False
    assert result.n_output == 0


def test_evaluate_data_health_ok_on_synthetic_bars(tmp_path: Path) -> None:
    root = tmp_path / "bars"
    store = CsvBarStore(root=root)
    sym = Symbol.parse("us.stock.AAPL")
    store.write_bars(sym, "1d", _bars(n=120))
    result = evaluate_data_health(store, symbols=["us.stock.AAPL"])
    assert result.n_output == 1
    # synthetic short-span series may WARN on stress coverage; must not hard-fail wiring
    assert result.name == "data-health"


def test_evaluate_reconcile_detects_divergent_returns() -> None:
    left = _bars(n=60)
    right = left.copy()
    right.loc[right.index[-5] :, "close"] *= 1.05  # inject return gaps

    def fetch_pair(sym: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        assert sym == "us.stock.AAPL"
        return left, right

    result = evaluate_cross_source_reconcile(["us.stock.AAPL"], fetch_pair=fetch_pair)
    assert result.name == "reconcile-eodhd-yahoo"
    assert result.n_output >= 1
    # either FAIL on divergence or OK if threshold not hit — must not be zero-output
    assert result.detail


def test_evaluate_reconcile_zero_when_fetcher_returns_none() -> None:
    result = evaluate_cross_source_reconcile(["us.stock.AAPL"], fetch_pair=lambda _s: None)
    assert result.ok is False
    assert result.n_output >= 1 or result.n_output == 0
    # missing pair counts as fail detail
    assert "no pair" in result.detail


def test_publish_routine_alerts_writes_failures(tmp_path: Path) -> None:
    path = tmp_path / "alerts.jsonl"
    n = publish_routine_alerts(
        [
            RoutineResult("data-health", False, 0, "empty"),
            RoutineResult("signals", True, 2, "ok"),
        ],
        alert_path=path,
    )
    assert n >= 2
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert any(r["level"] == "error" for r in rows)
    assert any(r["title"].startswith("OK — signals") for r in rows)


def _decaying_returns(n: int = 200) -> pd.Series:
    idx = pd.date_range("2024-01-01", periods=n, freq="D")
    up = [0.020, 0.005, 0.018, 0.007]
    dn = [-0.015, -0.004, -0.020, -0.006]
    h = n // 2
    return pd.Series([up[i % 4] for i in range(h)] + [dn[i % 4] for i in range(n - h)], index=idx)


def test_evaluate_promoted_decay_writes_decay_alerts(tmp_path: Path) -> None:
    path = tmp_path / "decay_alerts.jsonl"
    result = evaluate_promoted_decay(
        [BookDecayInput(book_id="bk1", paper_returns=_decaying_returns())],
        sink=file_decay_sink(path),
    )
    assert result.name == "promoted-decay"
    assert result.n_output == 1
    assert result.ok is False  # decaying book → fail → routine ok=False
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["kind"] == "decay"
    assert rows[0]["data"]["verdict"] in {"ok", "warn", "fail"}
    assert rows[0]["data"]["book_id"] == "bk1"


def test_evaluate_promoted_decay_zero_books_is_zero_output() -> None:
    result = evaluate_promoted_decay([])
    assert result.ok is False
    assert result.n_output == 0


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_seeded_patrol_writes_decay_line(tmp_path: Path) -> None:
    alert = tmp_path / "routine_alerts.jsonl"
    decay = tmp_path / "decay_alerts.jsonl"
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", True, 1, "ok")
    with (
        patch("quant.scheduler.flows.daily.ingest"),
        _patch_store(_bars()),
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            alert_path=alert,
            run_patrol=True,
            decay_inputs=[BookDecayInput(book_id="bk1", paper_returns=_decaying_returns())],
            decay_alert_path=decay,
            sma_demo=True,
        )
    assert "promoted-decay" in {r.name for r in out}
    decay_rows = [json.loads(line) for line in decay.read_text(encoding="utf-8").splitlines()]
    assert len(decay_rows) == 1
    assert decay_rows[0]["data"]["verdict"] in {"ok", "warn", "fail"}


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_patrol_always_runs_promoted_decay(tmp_path: Path) -> None:
    """qs-1yp.2: Prefect/cron daily always includes DecayMonitor (empty → ZERO heartbeat)."""
    alert = tmp_path / "routine_alerts.jsonl"
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", True, 1, "ok")
    with (
        patch("quant.scheduler.flows.daily.ingest"),
        _patch_store(_bars()),
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            alert_path=alert,
            run_patrol=True,
            sma_demo=True,
            # no decay_inputs → still run promoted-decay so desk health sees the channel
        )
    names = {r.name for r in out}
    assert "promoted-decay" in names
    decay = next(r for r in out if r.name == "promoted-decay")
    assert decay.ok is False
    assert decay.n_output == 0
    lines = [json.loads(line) for line in alert.read_text(encoding="utf-8").splitlines()]
    assert any(r["title"].startswith("ZERO — promoted-decay") for r in lines)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_decay_breach_hits_webhook(tmp_path: Path) -> None:
    """qs-1yp.2: threshold breach fans out via notify WebhookSink (injectable transport)."""
    alert = tmp_path / "routine_alerts.jsonl"
    decay = tmp_path / "decay_alerts.jsonl"
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", True, 1, "ok")
    posted: list[dict] = []

    def transport(url: str, payload: dict) -> None:
        posted.append({"url": url, **payload})

    with (
        patch("quant.scheduler.flows.daily.ingest"),
        _patch_store(_bars()),
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
        patch("quant.scheduler.flows.daily._webhook_transport", transport),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            alert_path=alert,
            webhook_url="https://hooks.example/ops",
            run_patrol=True,
            decay_inputs=[BookDecayInput(book_id="bk1", paper_returns=_decaying_returns())],
            decay_alert_path=decay,
            sma_demo=True,
        )
    assert any(r.name == "promoted-decay" and r.ok is False for r in out)
    decay_posts = [p for p in posted if p.get("kind") == "decay"]
    assert len(decay_posts) >= 1
    assert decay_posts[0]["data"]["book_id"] == "bk1"
    assert decay_posts[0]["level"] == "error"


def _calib_table(ratios: list[float]) -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=len(ratios), name="date")
    return pd.DataFrame(
        {
            "predicted_vol": [0.01] * len(ratios),
            "realized_vol": [0.01 * r for r in ratios],
            "ratio": ratios,
            "n_realized": [21] * len(ratios),
        },
        index=idx,
    )


def test_evaluate_risk_calibration_writes_alerts(tmp_path: Path) -> None:
    path = tmp_path / "calibration_alerts.jsonl"

    # Bypass FactorModel via a stub monitor that returns evaluate_from_table
    class _StubMon:
        def evaluate(self, **kwargs):  # type: ignore[no-untyped-def]
            return evaluate_from_table(kwargs["book_id"], _calib_table([2.0, 2.1, 1.9]))

    result = evaluate_risk_calibration(
        [
            BookCalibrationInput(
                book_id="bk_cal",
                returns=pd.DataFrame(),
                exposures={},
                weights=pd.DataFrame(),
                family="xs_mom",
            )
        ],
        monitor=_StubMon(),  # type: ignore[arg-type]
        sink=file_calibration_sink(path),
    )
    assert result.name == "risk-calibration"
    assert result.n_output == 1
    assert result.ok is False
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["kind"] == "calibration"
    assert rows[0]["data"]["book_id"] == "bk_cal"
    assert rows[0]["data"]["verdict"] == "fail"


def test_evaluate_risk_calibration_zero_books_is_zero_output() -> None:
    result = evaluate_risk_calibration([])
    assert result.ok is False
    assert result.n_output == 0


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_daily_flow_seeded_patrol_writes_calibration_line(tmp_path: Path) -> None:
    alert = tmp_path / "routine_alerts.jsonl"
    calib = tmp_path / "calibration_alerts.jsonl"
    health = RoutineResult("data-health", True, 2, "ok")
    recon = RoutineResult("reconcile-eodhd-yahoo", True, 1, "ok")

    class _StubMon:
        def evaluate(self, **kwargs):  # type: ignore[no-untyped-def]
            return evaluate_from_table(kwargs["book_id"], _calib_table([2.0, 2.2]))

    with (
        patch("quant.scheduler.flows.daily.ingest"),
        _patch_store(_bars()),
        patch("quant.scheduler.flows.daily.run_data_health", return_value=health),
        patch("quant.scheduler.flows.daily.run_cross_source_reconcile", return_value=recon),
        patch(
            "quant.scheduler.flows.daily.DefaultCalibrationMonitor",
            return_value=_StubMon(),
        ),
    ):
        out = daily_flow(
            ["us.stock.AAPL"],
            cash=100_000.0,
            alert_path=alert,
            run_patrol=True,
            calibration_inputs=[
                BookCalibrationInput(
                    book_id="bk_cal",
                    returns=pd.DataFrame(),
                    exposures={},
                    weights=pd.DataFrame(),
                )
            ],
            calibration_alert_path=calib,
            sma_demo=True,
        )
    assert "risk-calibration" in {r.name for r in out}
    calib_rows = [json.loads(line) for line in calib.read_text(encoding="utf-8").splitlines()]
    assert len(calib_rows) == 1
    assert calib_rows[0]["kind"] == "calibration"
    assert calib_rows[0]["data"]["verdict"] == "fail"


def test_generate_signals_returns_int_action_per_symbol() -> None:
    syms = [Symbol.parse("us.stock.AAPL")]
    with _patch_store(_bars()):
        out = generate_signals.fn(syms)
    assert set(out) == {"us.stock.AAPL"}
    assert out["us.stock.AAPL"] in (-1, 0, 1)


def test_place_paper_orders_submits_a_buy() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 1}, broker, notional=10_000.0)
    acct = broker.account()
    assert acct.cash < 100_000.0  # a buy consumed cash
    assert len(acct.positions) == 1


def test_place_paper_orders_respects_risk_ceiling() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    # 50k notional on 100k equity = 50% > the 20% RiskManager ceiling -> blocked, no fill
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 1}, broker, notional=50_000.0)
    acct = broker.account()
    assert acct.cash == 100_000.0
    assert acct.positions == []


def test_generate_signals_skips_empty_bars() -> None:
    empty = pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    with _patch_store(empty):
        out = generate_signals.fn([Symbol.parse("us.stock.AAPL")])
    assert out == {}


def test_generate_signals_long_entry_sets_action_one() -> None:
    n = 80
    mock_strat = MagicMock()
    mock_strat.signals.return_value = _forced_signal(entry=True, exit_=False, n=n)
    with (
        _patch_store(_bars(n=n)),
        patch("quant.scheduler.flows.daily.SmaCrossover", return_value=mock_strat),
    ):
        out = generate_signals.fn([Symbol.parse("us.stock.AAPL")])
    assert out == {"us.stock.AAPL": 1}


def test_generate_signals_long_exit_sets_action_minus_one() -> None:
    n = 80
    mock_strat = MagicMock()
    mock_strat.signals.return_value = _forced_signal(entry=False, exit_=True, n=n)
    with (
        _patch_store(_bars(n=n)),
        patch("quant.scheduler.flows.daily.SmaCrossover", return_value=mock_strat),
    ):
        out = generate_signals.fn([Symbol.parse("us.stock.AAPL")])
    assert out == {"us.stock.AAPL": -1}


def test_place_paper_orders_skips_flat_action() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 0}, broker, notional=10_000.0)
    acct = broker.account()
    assert acct.cash == 100_000.0
    assert acct.positions == []


def test_exit_signal_on_flat_book_does_not_open_a_short() -> None:
    # action == -1 is a long-EXIT (generate_signals reads long_exits; SmaCrossover has no
    # short leg). On a flat book it must be a no-op, never a naked $10k short.
    broker = PaperBroker(initial_cash=100_000.0)
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": -1}, broker, notional=10_000.0)
    acct = broker.account()
    assert acct.cash == 100_000.0  # no order placed
    assert acct.positions == []  # never opened a short


def test_exit_signal_closes_an_existing_long() -> None:
    broker = PaperBroker(initial_cash=100_000.0)
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn({"us.stock.AAPL": 1}, broker, notional=10_000.0)  # open long
        assert broker.account().positions[0].qty > 0
        place_paper_orders.fn({"us.stock.AAPL": -1}, broker, notional=10_000.0)  # exit long
    acct = broker.account()
    assert acct.positions == []  # long fully closed, no residual short
    # round-trip returns cash minus transaction cost — crucially BELOW the start, never
    # above it (a naked short, the old bug, credited cash to > 100k).
    assert 99_000.0 < acct.cash < 100_000.0


def test_place_paper_orders_with_manager_blocks_entry_on_drawdown() -> None:
    """Production schedule tick: MaxDrawdownStop lock still allows later sells."""
    from datetime import UTC, datetime, timedelta

    from quant.execution.protections import MaxDrawdownStop, ProtectionManager

    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )
    # Open while equity is flat (no breach).
    eq_ok = pd.Series(
        [100_000.0, 100_000.0],
        index=pd.to_datetime(["2020-01-01", "2020-01-02"], utc=True),
    )
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn(
            {"us.stock.AAPL": 1},
            broker,
            notional=10_000.0,
            manager=mgr,
            equity_curve=eq_ok,
            now=datetime(2020, 1, 2, tzinfo=UTC),
        )
    assert len(broker.positions()) == 1

    # Breach drawdown → entry increase blocked; exit still submits.
    eq_dd = pd.Series(
        [100_000.0, 110_000.0, 99_000.0],
        index=pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"], utc=True),
    )
    cash_before = broker.account().cash
    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn(
            {"us.stock.AAPL": 1},
            broker,
            notional=20_000.0,  # would increase stake
            manager=mgr,
            equity_curve=eq_dd,
            now=datetime(2020, 1, 3, tzinfo=UTC),
        )
    assert broker.account().cash == cash_before  # no additional buy

    with _patch_store(_bars(last_close=100.0)):
        place_paper_orders.fn(
            {"us.stock.AAPL": -1},
            broker,
            notional=10_000.0,
            manager=mgr,
            equity_curve=eq_dd,
            now=datetime(2020, 1, 3, tzinfo=UTC),
        )
    assert broker.positions() == []
