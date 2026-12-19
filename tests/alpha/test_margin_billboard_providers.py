"""MarginProvider (margin trading) + BillboardProvider (Dragon-Tiger list) — two more CN data axes.

Same decoupled pattern the guidance axis proved: a DataProvider turns an L0 jqdata table
into named PIT panels, AlphaDefs declare the requirement, the queue is unchanged. Both are
causal (yesterday's disclosed balance/seat-flow to trade today). No fornax/network —
frames injected.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.providers import BillboardProvider, MarginProvider
from quant.alpha.sources import billboard_alphas, margin_alphas


def _mtss() -> pd.DataFrame:
    # two codes, two days; AAA financing surges, BBB flat
    return pd.DataFrame(
        {
            "date": ["2020-01-02", "2020-01-02", "2020-01-03", "2020-01-03"],
            "sec_code": ["AAA", "BBB", "AAA", "BBB"],
            "fin_value": [100.0, 50.0, 200.0, 50.0],  # margin financing balance
            "sec_value": [10.0, 25.0, 10.0, 25.0],  # securities lending balance
            "fin_buy_value": [30.0, 5.0, 120.0, 5.0],
            "fin_refund_value": [10.0, 5.0, 20.0, 5.0],
        }
    )


def _billboard() -> pd.DataFrame:
    # AAA net-bought hard on the list; BBB net-sold; multiple seats aggregate
    return pd.DataFrame(
        {
            "code": ["AAA", "AAA", "BBB"],
            "day": ["2020-01-02", "2020-01-02", "2020-01-02"],
            "net_value": [8.0, 4.0, -6.0],
        }
    )


def test_margin_provider_named_panels_and_causal() -> None:
    prov = MarginProvider("cn.stock", mtss=_mtss())
    p = prov.panels("cn.stock")
    assert {"margin_bal", "short_ratio", "fin_flow"} <= set(p)
    # short_ratio = sec/(fin+sec): BBB (25/75=.33) > AAA (10/110=.09). shift(1) => the
    # 2020-01-02 balance is usable on 2020-01-03 (causal).
    sr = p["short_ratio"]
    d3 = pd.Timestamp("2020-01-03", tz="UTC")
    assert sr.loc[d3, "BBB"] > sr.loc[d3, "AAA"]
    assert p["margin_bal"].iloc[0].isna().all()  # first date NaN after causal shift


def test_billboard_provider_aggregates_net_by_day_code() -> None:
    prov = BillboardProvider("cn.stock", billboard=_billboard(), window=3)
    hot = prov.panels("cn.stock")["hot_net"]
    # AAA seats aggregate 8+4=12 (net buy) > BBB -6; visible from d+1 (causal)
    val = hot.dropna(how="all")
    assert (val["AAA"] > val["BBB"]).all()


def test_margin_alphas_declare_requirement_and_long_only_cn() -> None:
    alphas = margin_alphas("cn.stock")
    assert len(alphas) >= 3
    assert all("margin" in a.data_requirements and "ohlcv" in a.data_requirements for a in alphas)
    assert all(a.long_short is False for a in alphas)
    assert any("x_" in a.name or "rev" in a.name for a in alphas)  # includes a composite


def test_billboard_alphas_declare_requirement() -> None:
    alphas = billboard_alphas("cn.stock")
    assert len(alphas) >= 2
    assert all("billboard" in a.data_requirements for a in alphas)


def test_providers_empty_frames_graceful() -> None:
    assert MarginProvider("cn.stock", mtss=_mtss().iloc[:0]).panels("cn.stock")["margin_bal"].empty
    assert (
        BillboardProvider("cn.stock", billboard=_billboard().iloc[:0])
        .panels("cn.stock")["hot_net"]
        .empty
    )
