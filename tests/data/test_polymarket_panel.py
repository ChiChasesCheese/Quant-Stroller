"""Event panel: close/members wide tables of short-lived symbols; membership = alive window AND
liquidity."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.polymarket.panel import event_close_panel


def _seed(root: Path) -> None:
    base = root / "raw" / "polymarket"
    (base / "prices").mkdir(parents=True)
    pd.DataFrame(
        {
            "slug": ["full-year", "dies-june"],
            "token_id_yes": ["tA", "tB"],
            "closed": [False, True],
            "outcome_yes": [float("nan"), 1.0],
            "volume": [1e6, 5e5],
            "end_date": [
                pd.Timestamp("2025-01-01", tz="UTC"),
                pd.Timestamp("2024-06-30", tz="UTC"),
            ],
        }
    ).to_parquet(base / "markets.parquet")
    idx_a = pd.date_range("2024-01-01", "2024-12-31", freq="D", tz="UTC")
    pd.DataFrame({"ts": idx_a, "price": 0.5}).to_parquet(base / "prices" / "tA.parquet")
    idx_b = pd.date_range("2024-01-01", "2024-06-30", freq="D", tz="UTC")
    pd.DataFrame({"ts": idx_b, "price": 0.2}).to_parquet(base / "prices" / "tB.parquet")


def test_members_die_at_resolution(tmp_path: Path) -> None:
    _seed(tmp_path)
    close, members = event_close_panel(root=tmp_path)
    assert set(close.columns) == {"full-year", "dies-june"}
    assert bool(members.loc["2024-06-01", "dies-june"])
    assert not bool(members.loc["2024-07-01", "dies-june"])
    assert pd.isna(close.loc["2024-07-01", "dies-june"])  # no ffill after death
    assert close["full-year"].between(0, 1).all()


def test_volume_filter(tmp_path: Path) -> None:
    _seed(tmp_path)
    close, _ = event_close_panel(min_volume=6e5, root=tmp_path)
    assert list(close.columns) == ["full-year"]
