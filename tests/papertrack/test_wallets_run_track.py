"""Wallets x run_track — capital policy composed before LiveEngine.tick (qs-1yp.15).

Hermetic: synthetic panels only. Contracts:
- when BookSpec.wallets is set, every tick receives *sized* weights (not raw);
- gross shrinks to tradable_balance_ratio and never levers up;
- WalletsConfig loads from a yaml-shaped mapping (BookSpec/yaml seam).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pandas as pd
import pytest
import yaml

from quant.core.symbols import Symbol
from quant.execution.engine import LiveEngine
from quant.papertrack import BookSpec, Schedule, WalletsConfig, run_track


def _ts(day: str) -> pd.Timestamp:
    return pd.Timestamp(day, tz="UTC")


def _panel(n_days: int = 40) -> dict[str, pd.DataFrame]:
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    close = pd.DataFrame(
        {"AAA": 100.0 + pd.Series(range(n_days), dtype=float), "BBB": 50.0},
        index=idx,
    )
    return {"close": close}


def _raw_heavy(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    """Raw signal gross = 1.0 (0.6 + 0.4) — over a 0.5 tradable ratio."""
    return {"AAA": 0.6, "BBB": 0.4}


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="wallets_track",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_raw_heavy,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.80,
        max_gross_exposure=1.50,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


class TestWalletsConfigYaml:
    def test_from_mapping_round_trips_yaml_shaped_dict(self) -> None:
        raw = yaml.safe_load(
            """
            tradable_balance_ratio: 0.8
            max_open_trades: 5
            max_stake_ratio: 0.2
            min_stake_ratio: 0.02
            """
        )
        cfg = WalletsConfig.from_mapping(raw)
        assert cfg.tradable_balance_ratio == pytest.approx(0.8)
        assert cfg.max_open_trades == 5
        assert cfg.max_stake_ratio == pytest.approx(0.2)
        assert cfg.min_stake_ratio == pytest.approx(0.02)
        w = cfg.build()
        assert w.tradable_balance_ratio == pytest.approx(0.8)
        assert w.max_open_trades == 5

    def test_from_example_book_yaml(self) -> None:
        path = Path("config/books/wallets_example.yaml")
        doc = yaml.safe_load(path.read_text())
        cfg = WalletsConfig.from_mapping(doc["wallets"])
        assert cfg.tradable_balance_ratio == pytest.approx(0.80)
        assert cfg.max_open_trades == 5

    def test_bookspec_accepts_wallets_config(self) -> None:
        spec = _spec(wallets=WalletsConfig(tradable_balance_ratio=0.5, max_open_trades=1))
        assert spec.wallets is not None
        assert spec.wallets.tradable_balance_ratio == 0.5


class TestRunTrackComposesWalletsBeforeTick:
    def test_tick_receives_sized_weights_not_raw(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: list[dict[Symbol, float]] = []
        orig = LiveEngine.tick

        def spy(self, marks, targets, locked=None, now=None, **kwargs):  # type: ignore[no-untyped-def]
            seen.append(dict(targets))
            return orig(self, marks, targets, locked=locked, now=now, **kwargs)

        monkeypatch.setattr(LiveEngine, "tick", spy)
        run_track(
            _spec(wallets=WalletsConfig(tradable_balance_ratio=0.5)),
            panel=_panel(),
            out_root=None,
        )
        assert seen, "engine must tick at least once"
        # After warmup first monthly fire, every non-empty tick is gross-scaled to 0.5.
        non_empty = [t for t in seen if t]
        assert non_empty
        for targets in non_empty:
            gross = sum(abs(w) for w in targets.values())
            assert gross == pytest.approx(0.5)
            # Raw was AAA=0.6, BBB=0.4 -> scaled 0.5x -> 0.3 / 0.2
            by_code = {s.code: w for s, w in targets.items()}
            assert by_code["AAA"] == pytest.approx(0.3)
            assert by_code["BBB"] == pytest.approx(0.2)

    def test_without_wallets_raw_targets_reach_tick(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: list[float] = []
        orig = LiveEngine.tick

        def spy(self, marks, targets, locked=None, now=None, **kwargs):  # type: ignore[no-untyped-def]
            if targets:
                seen.append(sum(abs(w) for w in targets.values()))
            return orig(self, marks, targets, locked=locked, now=now, **kwargs)

        monkeypatch.setattr(LiveEngine, "tick", spy)
        run_track(_spec(), panel=_panel(), out_root=None)
        assert seen
        assert all(g == pytest.approx(1.0) for g in seen)


class TestGrossContractsNoLeverage:
    def test_run_track_weights_gross_contracts_never_amplifies(self) -> None:
        """Persisted/reconcile weights are sized: gross ≤ tradable, never > raw."""
        raw_gross = 1.0
        ratio = 0.5
        res = run_track(
            _spec(wallets=WalletsConfig(tradable_balance_ratio=ratio)),
            panel=_panel(),
            out_root=None,
        )
        live = res.weights[res.weights.abs().sum(axis=1) > 0]
        assert not live.empty
        for _, row in live.iterrows():
            gross = float(row.abs().sum())
            assert gross == pytest.approx(ratio)
            assert gross <= raw_gross + 1e-12

    def test_under_ratio_does_not_scale_up(self) -> None:
        def light(
            panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
        ) -> dict[str, float]:
            return {"AAA": 0.2, "BBB": 0.1}  # gross 0.3 < 0.8

        res = run_track(
            _spec(
                target_weights=light,
                wallets=WalletsConfig(tradable_balance_ratio=0.8),
            ),
            panel=_panel(),
            out_root=None,
        )
        live = res.weights[res.weights.abs().sum(axis=1) > 0]
        assert not live.empty
        for _, row in live.iterrows():
            assert float(row.abs().sum()) == pytest.approx(0.3)
