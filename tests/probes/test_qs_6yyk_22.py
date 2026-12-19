"""data seam shrink (qs-6yyk.22, shrink epic qs-6yyk).

Audit D3/D4/D9/D11 (PROBED/READ). The original plan was four independent folds, all in
``src/quant/data/`` -- after the user's new criterion (2026-08-18) it narrowed to three groups
A/C/D, and group B (panel_view) was rolled back and kept:

A. Five single-adapter alt-data ABCs (``InsiderSource`` / ``IPOCalendarSource`` /
   ``IssuanceSource`` / ``TrendSource`` / ``SentimentSource``) each have exactly one concrete
   subclass in the same package; folded into the concrete ``source.py`` (sentiment folded into
   ``sentiment/sources/alt_me_fng_src.py``, the file of the only concrete source), and
   ``base.py`` deleted.
B. **Kept, not deleted.** ``data/panel_view.py`` is the cadence-generic panel primitive designed
   in qs-v1nr (design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``).
   Statically "zero importers" does not mean unused -- agents/researchers often call it ad hoc
   to fetch a result without leaving an import trace; the shrink only deletes RETIRED / OUTDATED
   / DUPLICATE, and panel_view is a capability primitive (cadence generalisation; and
   `_rescale_prices` is still a real production dependency of panel.py), none of those three
   classes, so it stays.
C. ``crypto_universe.crypto_panel`` and ``panel.sp500_panel`` are both panel constructors with 0
   production calls that duplicate ``ohlcv_panels``; deleted. The ``Panel``/``UniversePanel``
   Protocols have zero nominal implementations; deleted.
D. The one-off adj diagnostic functions in ``data/reconcile.py``
   (``diagnose_adj_divergence`` / ``check_split_boundary`` /
   ``ohlc_close_adj_consistency``) have 0 src consumers and are used only by research scripts --
   moved to ``research/adj_diagnostics.py``.

This is the wrap-up probe of a task ticket, not a bug probe: red then green within the same PR,
no xfail -- it is a permanent regression guard. The positive control pins that the probe
measures "these symbols" and not spelling: ``quant.data.macro.base.MacroSource`` (the real seam
of 12 adapters) must still be an ABC; ``ohlcv_panels`` / ``reconcile_domain`` /
``crypto_top_n`` / ``panel_view`` must still be importable.
"""

from __future__ import annotations

from importlib.util import find_spec

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "quant.data.insider.base",
        "quant.data.ipo.base",
        "quant.data.issuance.base",
        "quant.data.trends.base",
        "quant.data.sentiment.base",
    ],
)
def test_alt_data_base_modules_are_gone(module: str) -> None:
    assert find_spec(module) is None, (
        f"{module} should have been folded (a single-adapter ABC does not hold as a seam)"
    )


def test_alt_data_concrete_sources_still_carry_column_contracts() -> None:
    """After the fold, the column-contract constants move with the concrete class; they are not
    deleted.
    """
    import quant.data.insider.source as insider_mod
    import quant.data.ipo.source as ipo_mod
    import quant.data.issuance.source as issuance_mod
    import quant.data.sentiment.sources.alt_me_fng_src as sentiment_mod
    import quant.data.trends.source as trends_mod

    assert insider_mod.RECORD_COLS and "filing_date" in insider_mod.RECORD_COLS
    assert ipo_mod.RECORD_COLS and "ipo_date" in ipo_mod.RECORD_COLS
    assert issuance_mod.RECORD_COLS and "filing_date" in issuance_mod.RECORD_COLS
    assert trends_mod.RECORD_COLS and "as_of" in trends_mod.RECORD_COLS
    assert sentiment_mod.SENTIMENT_COLS == ["series_id", "date", "value"]

    # concrete classes are now plain classes (no ABC parent) — instantiable directly.
    assert insider_mod.SecForm4Source().name == "sec"
    assert ipo_mod.StockAnalysisIPOSource().name == "stockanalysis"
    assert issuance_mod.SecIssuanceSource().name == "sec"
    assert trends_mod.PytrendsSource().name == "pytrends"
    assert sentiment_mod.AlternativeMeCryptoFngSource().name == "alternative_me_fng"


def test_panel_keeps_rescale_prices_helper() -> None:
    import quant.data.panel as panel

    assert hasattr(panel, "_rescale_prices")
    assert not hasattr(panel, "sp500_panel")


def test_crypto_universe_drops_duplicate_crypto_panel() -> None:
    import quant.data.crypto_universe as crypto_universe

    assert not hasattr(crypto_universe, "crypto_panel")
    assert hasattr(crypto_universe, "crypto_top_n")


def test_reconcile_adj_diagnostics_moved_to_research() -> None:
    import quant.data.reconcile as reconcile

    assert not hasattr(reconcile, "diagnose_adj_divergence")
    assert not hasattr(reconcile, "check_split_boundary")
    assert not hasattr(reconcile, "ohlc_close_adj_consistency")


# ---- Positive controls: the probe measures these symbols, not spelling --------------------


def test_macro_source_family_untouched_positive_control() -> None:
    """MacroSource is the real 12-adapter seam and is outside this ticket's fold scope."""
    import inspect

    from quant.data.macro.base import MacroSource

    assert inspect.isabstract(MacroSource) or getattr(MacroSource, "__abstractmethods__", None)


def test_surviving_data_symbols_still_importable_positive_control() -> None:
    from quant.data.panel import ohlcv_panels
    from quant.data.reconcile import reconcile_domain

    assert callable(ohlcv_panels)
    assert callable(reconcile_domain)


def test_panel_view_kept_as_capability_primitive_positive_control() -> None:
    """Group B rolled back (user's new criterion 2026-08-18): statically zero importers does not
    mean unused; panel_view is a capability-type cadence generalisation primitive (design:
    docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md), not
    RETIRED/OUTDATED/DUPLICATE, and is not deleted. panel.py's ``_rescale_prices`` is still
    imported back from here (one implementation, two callers, not a fork)."""
    from quant.data.panel_view import _rescale_prices, panel_view

    assert callable(panel_view)
    assert callable(_rescale_prices)
