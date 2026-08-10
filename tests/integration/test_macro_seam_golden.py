"""Golden master for the ``data -> macro`` seam (qs-e1nu.20).

This seam had no numeric guard, and the reason was concrete: there was no frozen macro
fixture anywhere in the repo. Every macro test built its inputs from
``np.random.default_rng`` or ``np.linspace`` and then asserted only shape, bounds, or
monotonicity — properties that survive almost any refactor. So the layer was covered in
the sense that it was executed, and uncovered in the sense that nothing pinned what it
*computes*.

The seam itself is unusually easy to break silently because it is implicit: ``quant.data.macro``
(disk/network acquisition) and ``quant.macro`` (pure computation) have **no import edge in
either direction**. Nothing but convention says a wide panel's ``UST10Y`` column is the
long yield leg, or that yields are in percent while ``HYG``/``LQD`` are price levels.
A units change, a column rename, a calendar re-alignment, or a reindex-vs-join swap moves
every downstream number with nothing to object.

``tests/fixtures/macro_store/`` freezes 2019-01-02 → 2020-06-30 of the five canonical
series, copied byte-for-byte out of ``market_data/macro/`` (the float32-widening artifacts
in the ETF legs are load-bearing for digest reproducibility). The window is chosen to make
the score actually move: it contains the Aug-2019 curve inversion, the COVID crash, and
calm stretches, so ``macro_risk_off_score`` traverses all four of its 0 / ⅓ / ⅔ / 1 levels
rather than sitting at a constant a refactor could never disturb.

Deliberately NOT repaired: the five series disagree on their calendars (376/388/377/377/377
rows), so the panel has real NaN holes. ``macro_risk_off_score`` maps NaN → 0.0 (i.e. "not
risk-off") through ``(spread_lag < 0).astype(float)``. Freezing that is the point — it is
exactly the kind of quiet behavior a digest should catch if someone "cleans it up".

Regolding ritual matches ``test_strategy_golden_e2e.py``: a red waypoint after an
intentional change is a feature. Update GOLDEN in the SAME PR and say why. Never loosen a
digest to make CI green.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.macro.base import MacroSource
from quant.data.macro.ingest import load_macro, macro_panel
from quant.data.macro.store import MacroStore
from quant.macro.indicators import (
    credit_spread_proxy,
    macro_risk_off_score,
    macro_risk_state,
    term_spread,
)
from quant.macro.overlay import MacroRegimeOverlay

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "macro_store"
IDS = ["UST10Y", "UST3M", "VIX", "HYG", "LQD"]
START = datetime(2019, 1, 2, tzinfo=UTC)
END = datetime(2020, 6, 30, tzinfo=UTC)

REGOLD = (
    "\nIntentional change to the data->macro seam? Update GOLDEN in this same PR and "
    "explain the shift in the commit message. Never loosen a digest just to pass CI."
)


def _digest(obj: pd.DataFrame | pd.Series) -> str:
    frame = obj.to_frame() if isinstance(obj, pd.Series) else obj
    hashed = pd.util.hash_pandas_object(frame.round(8).fillna(0.0), index=True)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()[:16]


class _NoNetworkSource(MacroSource):
    """Proves the golden is fixture-driven rather than assuming it.

    ``load_macro`` reaches for the network whenever ``fetched_envelope`` reports a gap —
    and a missing ``.meta.json`` sidecar reports the *whole window* as a gap. Injecting a
    source that raises turns "we forgot a sidecar" from a silent live fetch (nondeterministic,
    and a test that passes only on a machine with credentials) into a loud failure.
    """

    def fetch(
        self, series_ids: list[str], start: datetime, end: datetime
    ) -> pd.DataFrame:  # pragma: no cover - must never run
        raise AssertionError(
            f"macro golden tried to hit the network for {series_ids} "
            f"({start:%Y-%m-%d}..{end:%Y-%m-%d}) — the frozen fixture or its "
            ".meta.json sidecars are incomplete"
        )


def _store() -> MacroStore:
    return MacroStore(root=FIXTURE_ROOT)


def _panel() -> pd.DataFrame:
    return macro_panel(IDS, START, END, source=_NoNetworkSource(), store=_store())


def _legs(panel: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
    """The three-series reduction every macro entry point funnels through."""
    spread = term_spread(panel["UST10Y"], panel["UST3M"])
    credit = credit_spread_proxy(panel["HYG"], panel["LQD"])
    return spread, panel["VIX"], credit


GOLDEN = {
    # --- input layer: the frozen fixture itself ---
    "raw/long": "0ef29bb7efba061c",
    "panel/wide": "87d99374b91693a1",
    # --- transform layer: data columns -> macro inputs ---
    "legs/term_spread": "462ac8b1eabc83b0",
    "legs/credit_proxy": "58c19552af77b867",
    # --- canonical macro reduction (251 scored rows; visits all of 0/⅓/⅔/1) ---
    "score/risk_off": "82608d30330ddf49",
    "state/risk_on": "7338f5c8e5758924",
    # --- overlay applied to constant weights (91 de-risked days, 297 risk-on) ---
    "overlay/weights": "403cfb8a51f2f778",
}


def test_fixture_is_committed_and_complete() -> None:
    """Guards the guard: a missing sidecar would turn every test below into a live fetch."""
    assert FIXTURE_ROOT.is_dir(), f"missing frozen macro fixture at {FIXTURE_ROOT}"
    for sid in IDS:
        assert (FIXTURE_ROOT / f"{sid}.csv").is_file(), f"{sid}.csv missing"
        assert (FIXTURE_ROOT / f"{sid}.meta.json").is_file(), (
            f"{sid}.meta.json missing — load_macro would treat the window as a gap "
            "and hit the network"
        )


def test_fixture_frozen() -> None:
    """The *input* moved (someone regenerated the fixture) — distinct from logic moving."""
    raw = load_macro(IDS, START, END, source=_NoNetworkSource(), store=_store())
    assert list(raw.columns) == ["series_id", "date", "value"]
    assert _digest(raw) == GOLDEN["raw/long"], "macro fixture changed" + REGOLD


def test_panel_shape_is_the_documented_contract() -> None:
    """The seam's actual contract: wide, tz-aware UTC, requested column order."""
    panel = _panel()
    assert list(panel.columns) == IDS
    assert isinstance(panel.index, pd.DatetimeIndex)
    assert str(panel.index.tz) == "UTC"
    assert panel.index.is_monotonic_increasing
    assert panel.index.name == "date"


def test_panel_preserves_the_real_calendar_disagreement() -> None:
    """The NaN holes are real data, not a defect to be tidied away.

    UST3M trades on days the ETFs do not (and vice versa). Downstream, NaN silently
    becomes "not risk-off". If someone forward-fills or inner-joins here, every number
    below moves — this is the test that says so out loud.
    """
    panel = _panel()
    per_series_rows = panel.notna().sum()
    assert per_series_rows["UST3M"] > per_series_rows["UST10Y"], (
        "expected UST3M to cover more dates than UST10Y — fixture regenerated?"
    )
    assert panel.isna().to_numpy().any(), "calendar holes vanished — was the panel filled?"


def test_panel_digest() -> None:
    assert _digest(_panel()) == GOLDEN["panel/wide"], "data->macro panel moved" + REGOLD


def test_transform_leg_digests() -> None:
    spread, _vix, credit = _legs(_panel())
    assert _digest(spread) == GOLDEN["legs/term_spread"], "term_spread moved" + REGOLD
    assert _digest(credit) == GOLDEN["legs/credit_proxy"], "credit proxy moved" + REGOLD


def test_risk_off_score_digest() -> None:
    score = macro_risk_off_score(*_legs(_panel()))
    assert _digest(score) == GOLDEN["score/risk_off"], "macro_risk_off_score moved" + REGOLD


def test_risk_off_score_actually_traverses_its_range() -> None:
    """A constant score would make every digest above vacuous."""
    score = macro_risk_off_score(*_legs(_panel())).dropna()
    assert len(score) > 200, f"only {len(score)} scored rows — warm-up ate the window?"
    levels = set(score.round(6).unique())
    assert len(levels) >= 3, f"score barely moves ({levels}) — window not informative"
    assert score.max() > score.min()


def test_risk_state_digest() -> None:
    state = macro_risk_state(*_legs(_panel()))
    assert _digest(state.astype(float)) == GOLDEN["state/risk_on"], (
        "macro_risk_state moved" + REGOLD
    )


def test_overlay_digest() -> None:
    """Constant input weights make the output a pure function of the macro state."""
    panel = _panel()
    overlay = MacroRegimeOverlay.from_macro(*_legs(panel), risk_off_scale=0.0)
    weights = pd.DataFrame(1.0, index=panel.index, columns=["SPY"])
    assert _digest(overlay.apply(weights)) == GOLDEN["overlay/weights"], (
        "MacroRegimeOverlay moved" + REGOLD
    )


def test_overlay_actually_de_risks() -> None:
    """Guards the digest above: an overlay that never fires would still hash stably."""
    panel = _panel()
    overlay = MacroRegimeOverlay.from_macro(*_legs(panel), risk_off_scale=0.0)
    weights = pd.DataFrame(1.0, index=panel.index, columns=["SPY"])
    out = overlay.apply(weights)["SPY"]
    assert (out < 1.0).any(), "overlay never de-risked across COVID — is it wired up?"
    assert (out == 1.0).any(), "overlay never stayed risk-on — window not informative"


def test_no_golden_is_a_placeholder() -> None:
    """Bootstrapping guard: a TBD left in GOLDEN means the pin was never actually set."""
    placeholders = sorted(k for k, v in GOLDEN.items() if v == "TBD")
    assert not placeholders, f"unfilled golden digests: {placeholders}"
