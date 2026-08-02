"""FX reference data contract (qs-m8ez) — the rules that keep untradeable series out.

Every assertion here corresponds to a way the EODHD ``FOREX`` archive has already misled a
research run: both directions of a pair counted as two bets, a euro quote before the euro
existed, a pegged currency's flat history read as low volatility."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.fx import (
    canonical_pair,
    classify_pair,
    foreign_currency,
    fx_tradeable_universe,
    is_reciprocal_duplicate,
    snapshot_hours,
    split_pair,
    tradeable_start,
    usd_per_unit,
    usd_per_unit_panel,
)


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("EURUSD", ("EUR", "USD")),
        ("eur/usd", ("EUR", "USD")),
        ("fx.spot.USDJPY", ("USD", "JPY")),
        ("USD-CHF", ("USD", "CHF")),
    ],
)
def test_split_pair_accepts_the_symbol_shapes_in_use(
    symbol: str, expected: tuple[str, str]
) -> None:
    assert split_pair(symbol) == expected


def test_split_pair_rejects_non_pairs() -> None:
    with pytest.raises(ValueError, match="not a 6-letter FX pair"):
        split_pair("SPY")


@pytest.mark.parametrize(
    ("symbol", "klass"),
    [
        ("EURUSD", "g10_major"),
        ("USDJPY", "g10_major"),
        ("EURJPY", "g10_cross"),
        ("USDMXN", "em_direct"),
        ("USDPKR", "usd_exotic"),
        ("AEDPKR", "synthetic_cross"),  # the 657-pair class that produced IC 0.43
        ("USDUSD", "degenerate"),  # yes, this is in the archive AND in the model's universe
        ("SPY", "unknown"),
    ],
)
def test_classify_pair(symbol: str, klass: str) -> None:
    assert classify_pair(symbol) == klass


@pytest.mark.parametrize(
    ("given", "canonical"),
    [
        ("USDEUR", "EURUSD"),
        ("EURUSD", "EURUSD"),
        ("JPYUSD", "USDJPY"),
        ("USDGBP", "GBPUSD"),
        ("CHFUSD", "USDCHF"),
        ("JPYEUR", "EURJPY"),
        ("AEDPKR", "AEDPKR"),  # no convention to appeal to — left alone
        # USD is the base against every non-G10 currency — the market convention, and the
        # only direction any venue quotes. The first version of this table passed these
        # through unchanged and the panel loader found no data for "MXNUSD".
        ("MXNUSD", "USDMXN"),
        ("USDMXN", "USDMXN"),
        ("ZARUSD", "USDZAR"),
        ("USDHUF", "USDHUF"),
    ],
)
def test_canonical_pair_follows_market_convention(given: str, canonical: str) -> None:
    assert canonical_pair(given) == canonical


def test_reciprocal_duplicates_are_flagged() -> None:
    assert is_reciprocal_duplicate("JPYUSD")
    assert not is_reciprocal_duplicate("USDJPY")


def test_universe_has_no_reciprocal_duplicates() -> None:
    """The count IS the breadth. A universe holding both EURUSD and USDEUR claims twice the
    independent bets it has — and in this archive the inverted leg is also the dirtier one."""
    for tier in ("g10_major", "g10", "liquid"):
        pairs = fx_tradeable_universe(tier)  # type: ignore[arg-type]
        assert len(pairs) == len(set(pairs)), tier
        assert not any(is_reciprocal_duplicate(p) for p in pairs), tier
        canon = {canonical_pair(p) for p in pairs}
        assert len(canon) == len(pairs), tier


def test_g10_major_tier_is_the_nine_usd_pairs() -> None:
    pairs = fx_tradeable_universe("g10_major")
    assert len(pairs) == 9
    assert set(pairs) == {
        "EURUSD", "GBPUSD", "AUDUSD", "NZDUSD",
        "USDCAD", "USDCHF", "USDNOK", "USDSEK", "USDJPY",
    }  # fmt: skip
    assert all(classify_pair(p) == "g10_major" for p in pairs)


def test_tiers_are_nested_and_growing() -> None:
    major = set(fx_tradeable_universe("g10_major"))
    g10 = set(fx_tradeable_universe("g10"))
    liquid = set(fx_tradeable_universe("liquid"))
    assert major < g10 < liquid


def test_tradeable_start_respects_currency_inception() -> None:
    """The archive serves USDEUR back to 1979. The euro launched 1999-01-04; everything
    before is an ECU/DEM proxy, not a quote anyone dealt on."""
    assert tradeable_start("EURUSD") == pd.Timestamp("1999-01-04", tz="UTC")
    assert tradeable_start("EURJPY") == pd.Timestamp("1999-01-04", tz="UTC")


def test_tradeable_start_respects_free_float_dates() -> None:
    """A pegged series is flat then discretely devalued — near-zero variance with a fat left
    tail, which flatters every risk-adjusted metric computed over it."""
    assert tradeable_start("AUDUSD") == pd.Timestamp("1983-12-12", tz="UTC")
    assert tradeable_start("NZDUSD") == pd.Timestamp("1985-03-04", tz="UTC")
    # AUD/NZD inherits the LATER of the two legs' float dates.
    assert tradeable_start("AUDNZD") == pd.Timestamp("1985-03-04", tz="UTC")


def test_tradeable_start_defaults_to_generalized_float() -> None:
    """1971 rows exist for USDCHF, but Bretton Woods only truly ended in March 1973."""
    assert tradeable_start("USDCHF") == pd.Timestamp("1973-03-19", tz="UTC")


# ---------------------------------------------------- quote-convention normalization


def test_foreign_currency() -> None:
    assert foreign_currency("EURUSD") == "EUR"
    assert foreign_currency("USDJPY") == "JPY"
    assert foreign_currency("JPYUSD") == "JPY"  # canonicalized first
    with pytest.raises(ValueError, match="cross"):
        foreign_currency("EURJPY")


def test_usd_per_unit_flips_only_the_usd_base_pairs() -> None:
    """After normalization, up ALWAYS means the foreign currency strengthened vs USD.

    Rank nine majors without this and four of them enter with the sign flipped — the factor
    is then partly its own opposite, and reads as weak noise rather than as a bug."""
    px = pd.Series([100.0, 110.0])
    assert usd_per_unit("EURUSD", px).tolist() == [100.0, 110.0]
    assert usd_per_unit("USDJPY", px).tolist() == pytest.approx([0.01, 1 / 110.0])
    # A strengthening foreign currency is a RISING series for both conventions.
    assert usd_per_unit("EURUSD", pd.Series([1.0, 1.1])).is_monotonic_increasing
    assert usd_per_unit("USDJPY", pd.Series([150.0, 140.0])).is_monotonic_increasing


def test_usd_per_unit_panel_labels_by_foreign_currency() -> None:
    idx = pd.date_range("2024-01-01", periods=3, tz="UTC")
    panel = usd_per_unit_panel(
        {
            "EURUSD": pd.Series([1.10, 1.11, 1.12], index=idx),
            "USDJPY": pd.Series([150.0, 149.0, 148.0], index=idx),
        }
    )
    assert list(panel.columns) == ["EUR", "JPY"]
    assert panel["JPY"].is_monotonic_increasing  # yen strengthening = rising column


# ------------------------------------------------ archive snapshot-clock defect (qs-m8ez)


def test_the_archive_mixes_two_snapshot_clocks() -> None:
    """EUR/GBP are snapped at 22:00 UTC, the other majors at 00:00 — in the same directory,
    with the same schema. A cross-section built across both is partly a rank of the clock."""
    groups = snapshot_hours(fx_tradeable_universe("g10_major"))
    assert set(groups) == {22, 0, None}
    assert set(groups[22]) == {"EURUSD", "GBPUSD"}
    assert groups[None] == ["AUDUSD"]  # no consistent snapshot hour exists at all
    assert len(groups) > 1, "more than one group IS the finding"


def test_snapshot_hours_canonicalizes_direction() -> None:
    assert snapshot_hours(["USDEUR"]) == {22: ["EURUSD"]}
