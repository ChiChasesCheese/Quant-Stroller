"""OpenBB fundamentals — exploration live fetch via FMP ratios/metrics (mocked)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from quant.data.fundamentals.base import RECORD_COLS
from quant.data.openbb import fundamental_src as fund_mod
from quant.data.openbb.fundamental_src import OpenBBFundamentalSource
from quant.data.openbb.to_fundamentals import (
    OpenBBPitForbiddenError,
    assert_not_production_pit,
    to_fundamentals,
)


def test_assert_not_production_pit_blocks_false_pit() -> None:
    with pytest.raises(OpenBBPitForbiddenError):
        assert_not_production_pit(pit=True, has_filed_date=False)


def test_source_constructor_rejects_pit_true() -> None:
    with pytest.raises(OpenBBPitForbiddenError):
        OpenBBFundamentalSource(pit=True)


def test_to_fundamentals_allows_missing_filed_date_for_exploration() -> None:
    raw = pd.DataFrame({"period_end": ["2024-03-31"], "value": [1.23]})
    out = to_fundamentals(raw, ticker="AAPL", concept="revenue")
    assert out["filed_date"].isna().all()
    assert out["value"].iloc[0] == 1.23


def test_to_fundamentals_accepts_period_ending_and_concept_column() -> None:
    raw = pd.DataFrame(
        {
            "period_ending": ["2024-09-28"],
            "return_on_assets": [0.25],
            "gross_profit_margin": [0.46],
        }
    )
    out = to_fundamentals(raw, ticker="AAPL", concept="return_on_assets")
    assert list(out.columns) == RECORD_COLS
    assert out["value"].iloc[0] == pytest.approx(0.25)
    assert out["filed_date"].isna().all()


def test_injected_fetch_fn_still_works() -> None:
    def fetch_fn(*, ticker: str, concept: str, provider: str) -> pd.DataFrame:
        assert ticker == "AAPL"
        assert concept == "return_on_assets"
        assert provider == "fmp"
        return pd.DataFrame({"period_ending": ["2024-09-28"], "return_on_assets": [0.28]})

    src = OpenBBFundamentalSource(provider="fmp", fetch_fn=fetch_fn)
    out = src.fetch(["AAPL"], ["return_on_assets"])
    assert not out.empty
    assert out["concept"].iloc[0] == "return_on_assets"
    assert out["value"].iloc[0] == pytest.approx(0.28)


def test_live_fetch_without_fetch_fn_uses_obb_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, str]] = []

    def fake_obb(
        *,
        ticker: str,
        concept: str,
        provider: str,
    ) -> pd.DataFrame:
        calls.append({"ticker": ticker, "concept": concept, "provider": provider})
        return pd.DataFrame({"period_ending": ["2024-09-28"], concept: [0.33]})

    monkeypatch.setattr(fund_mod, "_obb_fundamental_concept", fake_obb)
    src = OpenBBFundamentalSource(provider="fmp")
    out = src.fetch(["AAPL"], ["return_on_assets"])
    assert calls == [{"ticker": "AAPL", "concept": "return_on_assets", "provider": "fmp"}]
    assert out["value"].iloc[0] == pytest.approx(0.33)
    assert out["filed_date"].isna().all()


def test_live_fetch_without_openbb_raises_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quant.data.openbb.client import OpenBBUnavailableError

    def _boom() -> Any:
        raise OpenBBUnavailableError("no openbb")

    monkeypatch.setattr(fund_mod, "require_openbb", _boom)
    src = OpenBBFundamentalSource(provider="fmp")
    with pytest.raises(OpenBBUnavailableError):
        src.fetch(["AAPL"], ["return_on_assets"])


def test_obb_fundamental_concept_routes_metrics_vs_ratios(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ROA → metrics; gross_profit_margin → ratios (provider=fmp)."""

    class _Result:
        def __init__(self, df: pd.DataFrame) -> None:
            self._df = df

        def to_df(self) -> pd.DataFrame:
            return self._df

    seen: list[str] = []

    def ratios(*, symbol: str, provider: str, **_kw: object) -> _Result:
        assert symbol == "AAPL"
        assert provider == "fmp"
        seen.append("ratios")
        return _Result(
            pd.DataFrame(
                {
                    "period_ending": ["2024-09-28"],
                    "gross_profit_margin": [0.46],
                    "net_profit_margin": [0.25],
                }
            )
        )

    def metrics(*, symbol: str, provider: str, **_kw: object) -> _Result:
        assert symbol == "AAPL"
        assert provider == "fmp"
        seen.append("metrics")
        return _Result(
            pd.DataFrame(
                {
                    "period_ending": ["2024-09-28"],
                    "return_on_assets": [0.30],
                    "enterprise_value": [3.5e12],
                }
            )
        )

    fake_obb = SimpleNamespace(
        equity=SimpleNamespace(fundamental=SimpleNamespace(ratios=ratios, metrics=metrics))
    )
    monkeypatch.setattr(fund_mod, "require_openbb", lambda: fake_obb)

    roa = fund_mod._obb_fundamental_concept(
        ticker="AAPL", concept="return_on_assets", provider="fmp"
    )
    gpm = fund_mod._obb_fundamental_concept(
        ticker="AAPL", concept="gross_profit_margin", provider="fmp"
    )
    assert "return_on_assets" in roa.columns
    assert "gross_profit_margin" in gpm.columns
    assert seen == ["metrics", "ratios"]
