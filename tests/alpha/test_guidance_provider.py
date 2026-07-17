"""GuidanceProvider — CN 业绩预告 (earnings guidance) as a PIT surprise panel.

CN A-shares mandatorily pre-announce earnings (业绩预告) with a forecast YoY-profit
range — a NATIVE earnings-surprise source (no analyst estimates needed, unlike US SUE).
This provider turns fin_forecast events into a (date x code) surprise panel, PIT-aligned:
the surprise is visible only from its ``pub_date`` onward and decays after an event
window (post-announcement drift horizon). No lookahead. Injected forecast frame — no
fornax/network.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.providers import GuidanceProvider


def _forecast() -> pd.DataFrame:
    # AAA: strong positive guidance on 2020-02-10; BBB: negative on 2020-02-10
    return pd.DataFrame(
        {
            "code": ["AAA", "BBB"],
            "pub_date": ["2020-02-10", "2020-02-10"],
            "end_date": ["2019-12-31", "2019-12-31"],
            "profit_ratio_min": [50.0, -40.0],
            "profit_ratio_max": [70.0, -20.0],
            "type": ["预增", "预减"],
        }
    )


def test_surprise_is_pit_visible_only_from_pubdate() -> None:
    prov = GuidanceProvider("cn.stock", forecast=_forecast(), window=60)
    g = prov.panels("cn.stock")["guidance"]
    before = pd.Timestamp("2020-02-05", tz="UTC")
    after = pd.Timestamp("2020-02-12", tz="UTC")
    assert pd.isna(g.reindex([before])["AAA"].iloc[0])  # no lookahead before pub_date
    assert g.reindex([after])["AAA"].iloc[0] == 60.0  # midpoint (50+70)/2 from pub_date
    assert g.reindex([after])["BBB"].iloc[0] == -30.0  # negative guidance surfaces negative


def test_surprise_decays_after_window() -> None:
    prov = GuidanceProvider("cn.stock", forecast=_forecast(), window=20)
    g = prov.panels("cn.stock")["guidance"]
    within = pd.Timestamp("2020-02-20", tz="UTC")  # ~7 trading days after
    beyond = pd.Timestamp("2020-05-01", tz="UTC")  # well past 20-day window
    assert g.reindex([within])["AAA"].iloc[0] == 60.0
    assert pd.isna(g.reindex([beyond], method=None)["AAA"].iloc[0])  # decayed to NaN


def test_higher_surprise_ranks_long() -> None:
    prov = GuidanceProvider("cn.stock", forecast=_forecast(), window=60)
    g = prov.panels("cn.stock")["guidance"]
    row = g.dropna(how="all").iloc[0]
    assert row["AAA"] > row["BBB"]  # positive guidance > negative -> higher=long holds


def test_provides_key_and_empty_forecast_is_graceful() -> None:
    assert GuidanceProvider("cn.stock", forecast=_forecast()).provides == ("guidance",)
    empty = GuidanceProvider("cn.stock", forecast=_forecast().iloc[:0])
    g = empty.panels("cn.stock")["guidance"]
    assert g.empty
