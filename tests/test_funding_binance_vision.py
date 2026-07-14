"""Binance Vision funding-rate archive: URL layout, zip parsing, normalization.

The puller reads the PUBLIC static S3 bucket (data.binance.vision) — monthly
fundingRate zips per USDT-margined perp. Tests are synthetic and network-free:
zip bytes are built in-test, the HTTP getter is injected.
"""

from __future__ import annotations

import io
import zipfile

import pandas as pd
import pytest

from quant.data.funding.binance_vision import (
    funding_zip_url,
    parse_funding_zip,
)


def _zip_bytes(name: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, csv_text)
    return buf.getvalue()


class TestFundingZipUrl:
    def test_monthly_funding_url_layout(self) -> None:
        assert funding_zip_url("BTCUSDT", 2024, 1) == (
            "https://data.binance.vision/data/futures/um/monthly/fundingRate/"
            "BTCUSDT/BTCUSDT-fundingRate-2024-01.zip"
        )

    def test_month_is_zero_padded(self) -> None:
        assert funding_zip_url("ETHUSDT", 2020, 9).endswith("ETHUSDT-fundingRate-2020-09.zip")


class TestParseFundingZip:
    def test_parses_headered_csv_to_normalized_frame(self) -> None:
        raw = _zip_bytes(
            "BTCUSDT-fundingRate-2024-01.csv",
            "calc_time,funding_interval_hours,last_funding_rate\n"
            "1704067200000,8,0.0001\n"
            "1704096000000,8,-0.0002\n",
        )
        df = parse_funding_zip(raw, symbol="BTCUSDT")
        assert list(df.columns) == [
            "symbol",
            "funding_time",
            "funding_rate",
            "interval_hours",
            "venue",
        ]
        assert (df["symbol"] == "BTCUSDT").all()
        assert (df["venue"] == "binance").all()
        # ms epoch -> tz-aware UTC
        assert str(df["funding_time"].dt.tz) == "UTC"
        assert df["funding_time"].iloc[0] == pd.Timestamp("2024-01-01 00:00:00", tz="UTC")
        assert df["funding_rate"].tolist() == [0.0001, -0.0002]
        assert df["interval_hours"].tolist() == [8, 8]

    def test_parses_headerless_csv(self) -> None:
        raw = _zip_bytes(
            "x.csv",
            "1704067200000,4,0.0003\n1704081600000,4,0.0004\n",
        )
        df = parse_funding_zip(raw, symbol="SOLUSDT")
        assert df["interval_hours"].tolist() == [4, 4]
        assert df["funding_rate"].tolist() == [0.0003, 0.0004]

    def test_legacy_two_column_csv_defaults_to_8h_interval(self) -> None:
        raw = _zip_bytes("x.csv", "1580947200000,0.0001\n")
        df = parse_funding_zip(raw, symbol="BTCUSDT")
        assert df["interval_hours"].tolist() == [8]

    def test_rows_sorted_and_deduped_on_funding_time(self) -> None:
        raw = _zip_bytes(
            "x.csv",
            "1704096000000,8,0.0002\n1704067200000,8,0.0001\n1704096000000,8,0.0002\n",
        )
        df = parse_funding_zip(raw, symbol="BTCUSDT")
        assert len(df) == 2
        assert df["funding_time"].is_monotonic_increasing


class TestKlinesAndMetricsUrls:
    def test_perp_klines_monthly_url(self) -> None:
        from quant.data.funding.binance_vision import klines_zip_url

        assert klines_zip_url("BTCUSDT", 2024, 1, plane="um") == (
            "https://data.binance.vision/data/futures/um/monthly/klines/"
            "BTCUSDT/1d/BTCUSDT-1d-2024-01.zip"
        )

    def test_spot_klines_monthly_url(self) -> None:
        from quant.data.funding.binance_vision import klines_zip_url

        assert klines_zip_url("BTCUSDT", 2024, 1, plane="spot") == (
            "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-01.zip"
        )

    def test_metrics_daily_url(self) -> None:
        from quant.data.funding.binance_vision import metrics_zip_url

        assert metrics_zip_url("BTCUSDT", "2024-01-02") == (
            "https://data.binance.vision/data/futures/um/daily/metrics/"
            "BTCUSDT/BTCUSDT-metrics-2024-01-02.zip"
        )


class TestParseKlinesZip:
    def test_parses_klines_to_bars(self) -> None:
        from quant.data.funding.binance_vision import parse_klines_zip

        # Vision klines: open_time,open,high,low,close,volume,close_time,... (12 cols)
        rows = [
            "1704067200000,42000,43000,41000,42500,120.5,1704153599999,1,2,3,4,0",
            "1704153600000,42500,44000,42000,43800,98.1,1704239999999,1,2,3,4,0",
        ]
        raw = _zip_bytes("BTCUSDT-1d-2024-01.csv", "\n".join(rows) + "\n")
        df = parse_klines_zip(raw, symbol="BTCUSDT")
        assert list(df.columns) == ["symbol", "ts", "open", "high", "low", "close", "volume"]
        assert str(df["ts"].dt.tz) == "UTC"
        assert df["close"].tolist() == [42500.0, 43800.0]

    def test_parses_headered_klines_and_microsecond_epochs(self) -> None:
        from quant.data.funding.binance_vision import parse_klines_zip

        # 2025+ vintages ship a header row and microsecond open_time epochs
        header = (
            "open_time,open,high,low,close,volume,close_time,quote_volume,"
            "count,taker_buy_volume,taker_buy_quote_volume,ignore"
        )
        row = "1704067200000000,42000,43000,41000,42500,120.5,1704153599999999,1,2,3,4,0"
        raw = _zip_bytes("x.csv", header + "\n" + row + "\n")
        df = parse_klines_zip(raw, symbol="BTCUSDT")
        assert df["ts"].iloc[0] == pd.Timestamp("2024-01-01 00:00:00", tz="UTC")


class TestArchiveAndLoad:
    def test_archive_writes_zips_skips_existing_and_tolerates_404(self, tmp_path) -> None:
        from quant.data.funding.binance_vision import archive_funding

        payload = _zip_bytes("x.csv", "1704067200000,8,0.0001\n")
        calls: list[str] = []

        def getter(url: str) -> bytes | None:
            calls.append(url)
            return None if "2020-01" in url else payload  # pre-listing month -> 404

        summary = archive_funding(
            ["BTCUSDT"], months=["2020-01", "2024-01"], root=tmp_path, getter=getter
        )
        assert summary == {"fetched": 1, "missing": 1, "skipped": 0}
        expected = tmp_path / "raw/binance/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2024-01.zip"
        assert expected.read_bytes() == payload

        # second run: existing zip is not re-fetched (idempotent, sealed raw)
        calls.clear()
        summary = archive_funding(
            ["BTCUSDT"], months=["2020-01", "2024-01"], root=tmp_path, getter=getter
        )
        assert summary["skipped"] == 1
        assert not any("2024-01" in u for u in calls)

    def test_load_funding_concatenates_and_sorts_all_symbols(self, tmp_path) -> None:
        from quant.data.funding.binance_vision import archive_funding, load_funding

        z1 = _zip_bytes("x.csv", "1704067200000,8,0.0001\n")
        z2 = _zip_bytes("x.csv", "1704067200000,4,-0.0005\n1704081600000,4,0.0002\n")

        def getter(url: str) -> bytes | None:
            return z1 if "BTCUSDT" in url else z2

        archive_funding(["BTCUSDT", "SOLUSDT"], months=["2024-01"], root=tmp_path, getter=getter)
        df = load_funding(tmp_path)
        assert len(df) == 3
        assert set(df["symbol"]) == {"BTCUSDT", "SOLUSDT"}
        assert df["funding_time"].is_monotonic_increasing


class TestAnnualizedFundingPanel:
    def test_mixed_interval_regimes_annualize_by_events_per_year(self) -> None:
        """8h symbol at 1bp/event -> 1095 events/yr -> 10.95%; 4h at 1bp -> 21.9%.

        THE reason interval_hours is in the contract: hard-coding 3x365 would
        halve the 4h symbol's annualized carry.
        """
        from quant.data.funding.panel import annualized_funding

        rows = []
        for h in range(0, 24, 8):
            rows.append(("BTCUSDT", pd.Timestamp(f"2024-01-01 {h:02d}:00", tz="UTC"), 0.0001, 8))
        for h in range(0, 24, 4):
            rows.append(("ALTUSDT", pd.Timestamp(f"2024-01-01 {h:02d}:00", tz="UTC"), 0.0001, 4))
        df = pd.DataFrame(
            rows, columns=["symbol", "funding_time", "funding_rate", "interval_hours"]
        )
        df["venue"] = "binance"
        panel = annualized_funding(df)
        assert panel.loc[pd.Timestamp("2024-01-01"), "BTCUSDT"] == pytest.approx(0.0001 * 8760 / 8)
        assert panel.loc[pd.Timestamp("2024-01-01"), "ALTUSDT"] == pytest.approx(0.0001 * 8760 / 4)

    def test_daily_funding_sum_books_actual_accrual(self) -> None:
        """The day's realized funding = plain sum of the day's events (no scaling)."""
        from quant.data.funding.panel import daily_funding_sum

        df = pd.DataFrame(
            {
                "symbol": ["BTCUSDT"] * 3,
                "funding_time": pd.to_datetime(
                    ["2024-01-01 00:00", "2024-01-01 08:00", "2024-01-01 16:00"], utc=True
                ),
                "funding_rate": [0.0001, 0.0002, -0.0001],
                "interval_hours": [8, 8, 8],
                "venue": "binance",
            }
        )
        panel = daily_funding_sum(df)
        assert panel.loc[pd.Timestamp("2024-01-01"), "BTCUSDT"] == pytest.approx(0.0002)
