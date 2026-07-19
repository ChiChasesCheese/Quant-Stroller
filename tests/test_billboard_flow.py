"""quant.alpha.billboard_flow — informed-flow event construction + causal panel (no network).

Pins the things that are easy to get wrong: (1) only "机构专用" seats count and the net is
buy-minus-sell normalized by turnover; (2) the daily panel is strictly point-in-time — an event is
visible only on trading days *after* its billboard day, so truncating the future never rewrites an
earlier row (the look-ahead counter-example); (3) the residualization is a row-local transform.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.billboard_flow import (
    INST_MARKER,
    cross_sectional_residual,
    event_panel,
    institutional_net_flow,
    rank_long_only,
)

RETAIL = "华泰证券股份有限公司深圳益田路荣超商务中心证券营业部"


def _seat(code, day, name, buy, sell, total):
    return {
        "code": code,
        "day": day,
        "sales_depart_name": name,
        "buy_value": buy,
        "sell_value": sell,
        "total_value": total,
    }


def _billboard() -> pd.DataFrame:
    # code AAA: institutional net BUY (+300 - 100 = +200) on a 2000 turnover day → +0.1
    # code BBB: institutional net SELL (+0 - 500) on a 5000 turnover day → -0.1
    rows = [
        _seat("AAA.XSHE", "2020-03-02", INST_MARKER, 300.0, 0.0, 2000.0),
        _seat("AAA.XSHE", "2020-03-02", INST_MARKER, 0.0, 100.0, 2000.0),
        _seat("AAA.XSHE", "2020-03-02", RETAIL, 900.0, 900.0, 2000.0),  # retail seat: ignored
        _seat("BBB.XSHG", "2020-03-02", INST_MARKER, 0.0, 500.0, 5000.0),
        _seat("BBB.XSHG", "2020-03-02", RETAIL, 100.0, 0.0, 5000.0),
    ]
    return pd.DataFrame(rows)


def test_institutional_net_flow_only_counts_institutional_seats() -> None:
    ev = institutional_net_flow(_billboard(), normalize=False)
    got = dict(zip(ev["code"], ev["net_inst"], strict=True))
    assert got["AAA.XSHE"] == 200.0  # 300 buy - 100 sell, retail 900/900 excluded
    assert got["BBB.XSHG"] == -500.0


def test_institutional_net_flow_normalizes_by_turnover() -> None:
    ev = institutional_net_flow(_billboard(), normalize=True)
    got = dict(zip(ev["code"], ev["net_inst"], strict=True))
    assert got["AAA.XSHE"] == 200.0 / 2000.0
    assert got["BBB.XSHG"] == -500.0 / 5000.0


def test_institutional_net_flow_empty_and_no_marker() -> None:
    assert list(institutional_net_flow(pd.DataFrame()).columns) == ["code", "day", "net_inst"]
    only_retail = pd.DataFrame([_seat("AAA.XSHE", "2020-03-02", RETAIL, 1.0, 1.0, 10.0)])
    out = institutional_net_flow(only_retail)
    assert out.empty and list(out.columns) == ["code", "day", "net_inst"]


def test_event_panel_visible_only_after_billboard_day() -> None:
    dates = pd.bdate_range("2020-03-02", periods=12, tz="UTC")
    events = pd.DataFrame({"code": ["AAA"], "day": ["2020-03-02"], "net_inst": [0.5]})
    panel = event_panel(events, dates, hold_days=3, publish_lag=1)
    assert panel.loc[dates[0], "AAA"] == 0.0  # the billboard day itself is NOT tradable
    assert (panel.loc[dates[1:4], "AAA"] == 0.5).all()  # held next 3 trading days
    assert panel.loc[dates[4], "AAA"] == 0.0  # decays after the window


def test_event_panel_truncation_invariance_no_lookahead() -> None:
    # The counter-example that would fire if a future event leaked backward: build the panel on the
    # full date grid and on a grid truncated before a later event; earlier rows must be identical.
    dates = pd.bdate_range("2020-03-02", periods=20, tz="UTC")
    events = pd.DataFrame(
        {
            "code": ["AAA", "AAA"],
            "day": ["2020-03-03", "2020-03-16"],  # a late event that must not touch early rows
            "net_inst": [0.3, 0.9],
        }
    )
    full = event_panel(events, dates, hold_days=4, publish_lag=1)
    cut = dates[:8]
    truncated = event_panel(events, cut, hold_days=4, publish_lag=1)
    pd.testing.assert_frame_equal(truncated, full.reindex(cut))


def test_event_panel_overlap_keeps_most_recent() -> None:
    dates = pd.bdate_range("2020-03-02", periods=12, tz="UTC")
    events = pd.DataFrame(
        {"code": ["AAA", "AAA"], "day": ["2020-03-02", "2020-03-04"], "net_inst": [0.2, 0.8]}
    )
    panel = event_panel(events, dates, hold_days=5, publish_lag=1)
    # the later (03-04) event's window overwrites the earlier one where they overlap
    assert panel.loc[dates[5], "AAA"] == 0.8


def test_event_panel_empty_events() -> None:
    dates = pd.bdate_range("2020-03-02", periods=5, tz="UTC")
    panel = event_panel(pd.DataFrame(columns=["code", "day", "net_inst"]), dates)
    assert panel.shape == (5, 0)


def test_cross_sectional_residual_removes_control() -> None:
    dates = pd.bdate_range("2020-03-02", periods=3, tz="UTC")
    cols = ["A", "B", "C", "D"]
    # signal = 2*control + noise-free constant → residual must be ~0 up to the intercept
    control = pd.DataFrame(
        [[1.0, 2.0, 3.0, 4.0], [-1.0, 0.0, 1.0, 2.0], [0.5, 1.5, 2.5, 3.5]],
        index=dates,
        columns=cols,
    )
    signal = 2.0 * control + 5.0
    resid = cross_sectional_residual(signal, control)
    assert np.allclose(resid.to_numpy(), 0.0, atol=1e-9)


def test_cross_sectional_residual_passthrough_when_too_few_names() -> None:
    dates = pd.bdate_range("2020-03-02", periods=1, tz="UTC")
    signal = pd.DataFrame([[1.0, 0.0, 0.0, 2.0]], index=dates, columns=list("ABCD"))
    control = pd.DataFrame([[0.1, 0.2, 0.3, 0.4]], index=dates, columns=list("ABCD"))
    # only 2 active (non-zero) names → below the 3-name floor → unchanged
    pd.testing.assert_frame_equal(cross_sectional_residual(signal, control), signal)


def test_rank_long_only_shape_dtype_and_weights_sum() -> None:
    dates = pd.bdate_range("2020-03-02", periods=4, tz="UTC")
    cols = list("ABCDE")
    rng = np.random.default_rng(0)
    panel = pd.DataFrame(rng.normal(size=(4, 5)), index=dates, columns=cols)
    w = rank_long_only(panel, frac=0.4)
    assert w.shape == (4, 5)
    assert w.to_numpy().dtype == np.float64
    assert (w >= 0).to_numpy().all()  # long-only
    assert np.allclose(w.sum(axis=1).to_numpy(), 1.0)  # fully invested when names active


def test_rank_long_only_handles_all_nan_row() -> None:
    dates = pd.bdate_range("2020-03-02", periods=2, tz="UTC")
    panel = pd.DataFrame([[0.0, 0.0, 0.0], [np.nan, 1.0, -1.0]], index=dates, columns=list("ABC"))
    w = rank_long_only(panel, frac=0.5)
    assert (w.loc[dates[0]] == 0.0).all()  # no active names → flat, no NaN
    assert not w.isna().to_numpy().any()
