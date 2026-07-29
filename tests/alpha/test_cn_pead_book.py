"""cn_pead — the deployable market-neutral guidance-PEAD book on the paper-track framework.

Pins the two things that make it correct: (1) the weight signal is causal — a guidance row only
enters the cross-section from its ``pub_date`` onward (using it earlier is lookahead); (2) the book
is market-neutral by construction — a long top-surprise basket summing to +1 against a -1 index
hedge leg. Synthetic panels, zero network.
"""

from __future__ import annotations

import pandas as pd

from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights


def _close_panel() -> pd.DataFrame:
    idx = pd.date_range("2026-01-30", "2026-03-31", freq="B", tz="UTC")
    cols = ["000001", "000002", "600000", "600519", "INDEX"]
    return pd.DataFrame(100.0, index=idx, columns=cols)


def _guidance() -> pd.DataFrame:
    # 000001 strong beat announced 2026-02-10; 600000 miss same period; others flat/late
    return pd.DataFrame(
        {
            "code": ["000001", "000002", "600000", "600519"],
            "end_date": pd.to_datetime(["2026-03-31"] * 4),
            "pub_date": pd.to_datetime(["2026-02-10", "2026-02-10", "2026-02-10", "2026-04-20"]),
            "profit_ratio_min": [80.0, 5.0, -40.0, 200.0],
            "profit_ratio_max": [100.0, 15.0, -20.0, 220.0],
        }
    )


def test_weights_are_market_neutral() -> None:
    w = pead_neutral_weights(_close_panel(), _guidance(), frac=0.5, index_col="INDEX")
    reb = w[w.abs().sum(axis=1) > 0]
    assert not reb.empty
    row = reb.iloc[-1]
    assert row["INDEX"] == -1.0  # short the index hedge leg
    assert row.drop("INDEX").sum() == 1.0  # long basket sums to +1 -> net zero exposure


def test_weights_rank_by_guidance_surprise() -> None:
    w = pead_neutral_weights(_close_panel(), _guidance(), frac=0.5, index_col="INDEX")
    # by month end (Feb) only 000001/000002/600000 are visible; 600519's pub_date is in April.
    feb_end = w.loc[: pd.Timestamp("2026-02-28", tz="UTC")]
    row = feb_end[feb_end.abs().sum(axis=1) > 0].iloc[-1]
    # top-half by surprise = 000001 (beat) held long; 600000 (miss) not held; 600519 NOT visible yet
    assert row["000001"] > 0
    assert row["600000"] == 0.0
    assert row["600519"] == 0.0  # causal: not usable before its pub_date


def test_weights_are_causal_no_lookahead() -> None:
    """600519's blowout guidance (pub 2026-04-20) must never appear before that date."""
    w = pead_neutral_weights(_close_panel(), _guidance(), frac=0.5, index_col="INDEX")
    before_pub = w.loc[: pd.Timestamp("2026-04-19", tz="UTC")]
    assert (before_pub["600519"] == 0.0).all()


def test_book_callback_reads_latest_row_causally() -> None:
    w = pead_neutral_weights(_close_panel(), _guidance(), frac=0.5, index_col="INDEX")
    book = cn_pead_neutral_book(w, universe=tuple(_close_panel().columns))
    assert book.market == "cn.stock"
    assert "INDEX" in book.universe
    panel = {"close": _close_panel()}
    # before any rebalance fired -> None (warm-up, keep current)
    early = book.target_weights(panel, pd.Timestamp("2026-01-30", tz="UTC"), "close")
    late = book.target_weights(panel, pd.Timestamp("2026-02-27", tz="UTC"), "close")
    assert early is None
    assert late is not None
    assert late["INDEX"] == -1.0


def test_book_risk_caps_have_headroom_for_the_now_charged_short_leg() -> None:
    """qs-243k: RiskManager's max_position_pct/max_gross_exposure used to skip
    SELL orders entirely, so the -1.0 INDEX short leg above was never actually
    charged against these caps. Now that it is, the caps must be sized for the
    book's real target gross (long ~1.0 + short ~1.0 = ~2.0) and for a single
    order that is ~100% of equity (one INDEX short, or a degenerate 1-name
    basket) — not the pre-qs-243k values that silently relied on the bypass."""
    w = pead_neutral_weights(_close_panel(), _guidance(), frac=0.5, index_col="INDEX")
    book = cn_pead_neutral_book(w, universe=tuple(_close_panel().columns))
    assert book.max_position_pct >= 1.0
    assert book.max_gross_exposure >= 2.0
