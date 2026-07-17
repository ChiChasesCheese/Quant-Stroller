"""Deribit funding reconciliation: parse the public API payload, compare venues.

Deribit is the cross-check source for the Binance Vision funding history
(2019→, public API, no auth). OKX's history endpoint returns empty in practice
— execution-on-OKX vs history-on-Binance basis risk is documented in the
contract instead. Network-free: payloads are synthetic dicts.
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.funding.deribit import parse_funding_history, reconcile_funding


class TestParseFundingHistory:
    def test_parses_8h_points_to_normalized_frame(self) -> None:
        payload = {
            "result": [
                {"timestamp": 1704067200000, "interest_8h": 0.00012, "index_price": 42000.0},
                {"timestamp": 1704096000000, "interest_8h": -0.00005, "index_price": 42400.0},
            ]
        }
        df = parse_funding_history(payload, symbol="BTCUSDT")
        assert list(df.columns) == [
            "symbol",
            "funding_time",
            "funding_rate",
            "interval_hours",
            "venue",
        ]
        assert (df["venue"] == "deribit").all()
        assert (df["interval_hours"] == 8).all()
        assert df["funding_time"].iloc[0] == pd.Timestamp("2024-01-01 00:00:00", tz="UTC")
        assert df["funding_rate"].tolist() == [0.00012, -0.00005]


class TestReconcileFunding:
    def test_identical_series_reconcile_perfectly(self) -> None:
        times = pd.date_range("2024-01-01", periods=90, freq="8h", tz="UTC")
        rates = [0.0001 * ((i % 7) - 3) for i in range(90)]
        mk = lambda venue: pd.DataFrame(  # noqa: E731
            {
                "symbol": "BTCUSDT",
                "funding_time": times,
                "funding_rate": rates,
                "interval_hours": 8,
                "venue": venue,
            }
        )
        rep = reconcile_funding(mk("binance"), mk("deribit"))
        assert rep["n_overlap"] == 30  # daily level: 90 events / 3-per-day
        assert rep["corr"] == pytest.approx(1.0)
        assert rep["mean_abs_diff"] == pytest.approx(0.0)

    def test_reports_daily_level_deviation_between_venues(self) -> None:
        """Venue rates differ per-event; reconcile on the DAILY sum (the PnL-relevant
        quantity) so 8h-grid misalignment between venues does not poison the check."""
        times = pd.date_range("2024-01-01", periods=30, freq="8h", tz="UTC")
        a = pd.DataFrame(
            {
                "symbol": "BTCUSDT",
                "funding_time": times,
                "funding_rate": 0.0001,
                "interval_hours": 8,
                "venue": "binance",
            }
        )
        b = a.assign(venue="deribit", funding_rate=0.0002)
        rep = reconcile_funding(a, b)
        # daily sums: 0.0003 vs 0.0006 -> mean abs diff 0.0003
        assert rep["mean_abs_diff"] == pytest.approx(0.0003)
        assert rep["n_overlap"] == 10
