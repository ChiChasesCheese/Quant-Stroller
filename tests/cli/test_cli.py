"""CLI smoke tests using click.testing.CliRunner — no network calls."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from click.testing import CliRunner

from quant.cli import cli


def _fake_bars() -> pd.DataFrame:
    idx = pd.date_range("2024-01-02", periods=60, freq="D", tz="UTC")
    close = [100.0 + i for i in range(60)]
    return pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    )


def test_ingest_invokes_source(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(tmp_path / "cli.duckdb"))
    # settings() is lru_cached — clear so the env override takes effect
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    runner = CliRunner()
    # us.stock's default is now the lake-only RawSource (fornax single source of truth);
    # patch it so the CLI ingest→store→output wiring is exercised without a real lake.
    with patch("quant.data.sources.raw_src.RawSource.fetch_bars", return_value=_fake_bars()):
        result = runner.invoke(
            cli, ["ingest", "-s", "us.stock.AAPL", "--start", "2024-01-01", "--end", "2024-03-01"]
        )
    assert result.exit_code == 0, result.output
    assert "Wrote" in result.output


def test_symbols_command(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(tmp_path / "cli2.duckdb"))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    # Seed one symbol
    from quant.core.symbols import Symbol
    from quant.data.storage.duckdb_store import DuckDBStore

    store = DuckDBStore(path=tmp_path / "cli2.duckdb")
    store.write_bars(Symbol.parse("us.stock.AAPL"), "1d", _fake_bars())
    store.close()

    runner = CliRunner()
    result = runner.invoke(cli, ["symbols"])
    assert result.exit_code == 0, result.output
    assert "us.stock.AAPL" in result.output


def test_backtest_missing_data_exits_nonzero(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(tmp_path / "cli3.duckdb"))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    runner = CliRunner()
    result = runner.invoke(cli, ["backtest", "-s", "us.stock.NOPE"])
    assert result.exit_code == 2
    assert "run `quant ingest` first" in result.output


def test_backtest_end_to_end(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "cli4.duckdb"
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(db))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    from quant.core.symbols import Symbol
    from quant.data.storage.duckdb_store import DuckDBStore

    store = DuckDBStore(path=db)
    store.write_bars(Symbol.parse("us.stock.AAPL"), "1d", _fake_bars())
    store.close()

    runner = CliRunner()
    result = runner.invoke(cli, ["backtest", "-s", "us.stock.AAPL", "--fast", "5", "--slow", "20"])
    # `quant backtest` runs the NautilusEngine (the e2e default). With the [nautilus]
    # extra it produces a report; without it, it exits 2 with install guidance.
    try:
        import nautilus_trader  # noqa: F401

        assert result.exit_code == 0, result.output
        assert "Backtest" in result.output
        assert "sharpe" in result.output
    except ImportError:
        assert result.exit_code == 2
        assert "nautilus" in result.output.lower()


def _fake_panels() -> dict[str, pd.DataFrame]:
    # A tiny synthetic (date x ticker) panel so the experiment command can be
    # exercised without touching the full committed baseline — fast + deterministic.
    idx = pd.date_range("2018-01-01", periods=300, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (300, 6)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(6)],
    )
    return {"close": close, "open": close}


def _fake_panels_with_volume() -> dict[str, pd.DataFrame]:
    # 20-name synthetic with volume so the factor-report command (needs a real cross-section
    # for the risk model + a liquidity/ADV factor) runs fast and offline.
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    cols = [f"S{i:02d}" for i in range(20)]
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (600, 20)), axis=0), index=idx, columns=cols
    )
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (600, 20)), index=idx, columns=cols)
    return {"close": close, "open": close, "volume": volume}


def test_factor_report_command() -> None:
    # The Citadel risk layer (F1-F5) surfaced through the CLI on a synthetic panel.
    with patch(
        "quant.reports.commands.load_us_stock_panels", return_value=_fake_panels_with_volume()
    ):
        result = CliRunner().invoke(cli, ["factor-report"])
    assert result.exit_code == 0, result.output
    assert "risk model (ols)" in result.output
    assert "factor share" in result.output
    assert "capacity @10% ADV" in result.output
    assert "transient factor" in result.output


def test_factor_report_gls_flag() -> None:
    with patch(
        "quant.reports.commands.load_us_stock_panels", return_value=_fake_panels_with_volume()
    ):
        result = CliRunner().invoke(cli, ["factor-report", "--fit", "gls", "--lookback", "120"])
    assert result.exit_code == 0, result.output
    assert "risk model (gls)" in result.output


def test_factor_report_ensemble_flag() -> None:
    # --ensemble adds the F2 blend + the optimizer's neutral target book.
    with patch(
        "quant.reports.commands.load_us_stock_panels", return_value=_fake_panels_with_volume()
    ):
        result = CliRunner().invoke(cli, ["factor-report", "--ensemble", "--lookback", "120"])
    assert result.exit_code == 0, result.output
    assert "F2 ensemble" in result.output
    assert "combo" in result.output
    assert "optimizer target book" in result.output
    assert "sum(w)" in result.output


@pytest.mark.baseline_data
def test_experiment_end_to_end_on_baseline_data() -> None:
    # Runs the built-in 12-1 momentum signal through run_experiment on the research
    # baseline (the vendor-provisioned local cache — see quant.data.provision) and
    # renders the report.
    runner = CliRunner()
    result = runner.invoke(cli, ["experiment"])
    assert result.exit_code == 0, result.output
    assert "Verdict" in result.output
    assert "OOS Sharpe" in result.output
    assert "cli_momentum" in result.output


@pytest.mark.baseline_data
def test_book_end_to_end_on_baseline_data() -> None:
    # Runs the Citadel-style pod book (3 hedged sleeves -> allocate -> gate_book) on the
    # research baseline (the vendor-provisioned local cache) and prints a verdict + each gate.
    runner = CliRunner()
    result = runner.invoke(cli, ["book"])
    assert result.exit_code == 0, result.output
    assert "BOOK verdict:" in result.output
    assert "deflated_sharpe" in result.output
    assert "diversification" in result.output


def test_experiment_with_synthetic_panel_and_flags() -> None:
    # Patch the panel loader to a tiny synthetic panel: exercises the flags and the
    # full render path quickly, independent of the committed data's magnitude.
    runner = CliRunner()
    with patch("quant.experiment.commands.load_us_stock_panels", return_value=_fake_panels()):
        result = runner.invoke(
            cli,
            ["experiment", "--lookback", "20", "--holding", "5", "--top-frac", "0.5"],
        )
    assert result.exit_code == 0, result.output
    assert "Verdict" in result.output
    assert "OOS Sharpe" in result.output


def test_parse_date_is_utc() -> None:
    from quant.data.commands import parse_date

    dt = parse_date("2024-06-01")
    assert dt.tzinfo is not None
    assert dt == datetime.fromisoformat("2024-06-01T00:00:00+00:00")


def test_load_us_stock_panels_missing_raises_click_exception() -> None:
    # Thin wrapper turns FileNotFoundError into a ClickException for offline cmds.
    import click

    from quant.data.commands import load_us_stock_panels

    with (
        patch(
            "quant.data.baseline.load_us_stock_panels",
            side_effect=FileNotFoundError("no baseline cache"),
        ),
        pytest.raises(click.ClickException, match="no baseline cache"),
    ):
        load_us_stock_panels()


def test_backtest_unknown_strategy_exits_nonzero(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "cli_unknown_strat.duckdb"
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(db))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    from quant.core.symbols import Symbol
    from quant.data.storage.duckdb_store import DuckDBStore

    store = DuckDBStore(path=db)
    store.write_bars(Symbol.parse("us.stock.AAPL"), "1d", _fake_bars())
    store.close()

    result = CliRunner().invoke(
        cli, ["backtest", "-s", "us.stock.AAPL", "--strategy", "no_such_strat"]
    )
    assert result.exit_code == 2
    assert "Unknown strategy" in result.output


def test_show_no_data(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(tmp_path / "cli_show_empty.duckdb"))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    result = CliRunner().invoke(cli, ["show", "-s", "us.stock.NOPE"])
    assert result.exit_code == 0, result.output
    assert "No data for" in result.output


def test_show_prints_tail(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "cli_show.duckdb"
    monkeypatch.setenv("QUANT_DUCKDB_PATH", str(db))
    from quant.config import settings as get_settings

    get_settings.cache_clear()

    from quant.core.symbols import Symbol
    from quant.data.storage.duckdb_store import DuckDBStore

    store = DuckDBStore(path=db)
    store.write_bars(Symbol.parse("us.stock.AAPL"), "1d", _fake_bars())
    store.close()

    result = CliRunner().invoke(cli, ["show", "-s", "us.stock.AAPL", "-n", "3"])
    assert result.exit_code == 0, result.output
    lines = [ln for ln in result.output.splitlines() if ln.strip()]
    # header + exactly the last 3 of the 60 seeded bars (closes 100.0 + i)
    assert "close" in lines[0]
    assert len(lines) == 4, result.output
    assert "157.0" in lines[1]
    assert "159.0" in lines[3]


def test_scoreboard_empty_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    result = CliRunner().invoke(cli, ["scoreboard", "--ledger", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "No experiments in" in result.output


def test_scoreboard_command(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment.ledger import record

    base = {
        "lookback": 252,
        "holding": 21,
        "n_trials": 2,
        "gate_data_quality": "ok",
        "gate_truncation_invariance": "ok",
        "gate_crowding": "ok",
    }
    record(
        {
            **base,
            "exp_id": "win",
            "family": "fx_value",
            "verdict": "PASS",
            "sharpe": 0.61,
            "gate_deflated_sharpe": "ok",
        },
        root=tmp_path,
    )
    record(
        {
            **base,
            "exp_id": "lose",
            "family": "fx_carry",
            "verdict": "REJECT",
            "sharpe": 0.28,
            "gate_deflated_sharpe": "fail",
        },
        root=tmp_path,
    )

    result = CliRunner().invoke(cli, ["scoreboard", "--ledger", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "fx_value" in result.output and "deflated_sharpe" in result.output
    assert "1 cleared all four gates" in result.output  # the multiple-testing summary line


def test_scoreboard_degrades_past_an_unreadable_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """qs-e1nu.23's display-seam tolerance must survive the qs-e1nu.11 move.

    ``scoreboard_cmd`` moved from ``cli.py`` to ``experiment/commands.py``, and the two
    landed in the same release. Nothing at the CLI level pinned the tolerance — both
    scoreboard tests above feed a *healthy* ledger, so dropping the keyword would have
    merged green while ``quant scoreboard`` went back to dying on one bad byte. Printing
    most of the history beats printing none; nobody is charged for what a terminal renders.
    """
    from quant.experiment.ledger import record

    record(
        {
            "exp_id": "win",
            "family": "fx_value",
            "verdict": "PASS",
            "sharpe": 0.61,
            "lookback": 252,
            "holding": 21,
            "n_trials": 2,
            "gate_data_quality": "ok",
            "gate_truncation_invariance": "ok",
            "gate_crowding": "ok",
            "gate_deflated_sharpe": "ok",
        },
        root=tmp_path,
    )
    good = next(tmp_path.glob("*.parquet")).read_bytes()
    (tmp_path / "half.parquet").write_bytes(good[: len(good) // 2])

    result = CliRunner().invoke(cli, ["scoreboard", "--ledger", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "fx_value" in result.output, result.output


def test_the_truncated_ledger_fixture_really_bites_positive_control(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The fixture above must be genuinely unreadable, or its green proves nothing.

    Same directory, read the way the *charging* seam reads it (tolerance off, which is
    what ``scoreboard_cmd`` would be doing if the keyword were dropped): it must raise.
    """
    import duckdb

    from quant.experiment.ledger import load_ledger, record

    record(
        {"exp_id": "e0", "family": "fam", "verdict": "REJECT", "sharpe": 0.1, "n_trials": 1},
        root=tmp_path,
    )
    good = next(tmp_path.glob("*.parquet")).read_bytes()
    (tmp_path / "half.parquet").write_bytes(good[: len(good) // 2])

    with pytest.raises(duckdb.Error):
        load_ledger(tmp_path)


def test_jungle_autoloop_cli_forwards_n_jobs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """qs-nglo: ``--n-jobs`` reaches ``run_autoloop`` (which hands it to ``run_queue``)."""
    with patch("quant.experiment.jungle_autoloop.run_autoloop") as autoloop:
        autoloop.return_value.summary_line.return_value = "ok"
        autoloop.return_value.proposed = ()
        result = CliRunner().invoke(
            cli,
            ["jungle-autoloop", "--dry-run", "--n-jobs", "4", "--ledger-root", str(tmp_path)],
        )
    assert result.exit_code == 0, result.output
    assert autoloop.call_args.kwargs["n_jobs"] == 4


def test_jungle_autoloop_cli_defaults_to_serial(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Default is serial — opting into loky processes is always explicit."""
    with patch("quant.experiment.jungle_autoloop.run_autoloop") as autoloop:
        autoloop.return_value.summary_line.return_value = "ok"
        autoloop.return_value.proposed = ()
        result = CliRunner().invoke(
            cli, ["jungle-autoloop", "--dry-run", "--ledger-root", str(tmp_path)]
        )
    assert result.exit_code == 0, result.output
    assert autoloop.call_args.kwargs["n_jobs"] == 1


def test_jungle_autoloop_cli_renders_same_family_parallel_error_cleanly(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """qs-u201: ``SameFamilyParallelError`` is no longer raised by the real ``run_queue``
    (the real fix — ``run_experiment`` split into a parallel stage A + a serial,
    queue-ordered stage B — removed the reason it existed), but the CLI's ``except`` clause
    for it is retained defensively. Pin that IF it were ever raised, it still surfaces as a
    clean CLI error naming the ticket, not a traceback — not reachable via ``run_queue``
    itself anymore, only via this direct monkeypatch."""
    from quant.experiment.alpha_queue import SameFamilyParallelError

    def _boom(*_a: object, **_k: object) -> None:
        raise SameFamilyParallelError("n_jobs=2 refused: ... Tracking ticket: qs-u201.")

    monkeypatch.setattr("quant.experiment.jungle_autoloop.run_queue", _boom)
    result = CliRunner().invoke(
        cli, ["jungle-autoloop", "--n-jobs", "2", "--ledger-root", str(tmp_path)]
    )
    assert result.exit_code != 0
    assert "qs-u201" in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)
