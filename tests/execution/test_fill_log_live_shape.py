"""The fill log must be able to read back what it wrote itself (qs-eqnr).

`arrival_price is None` is a value that **only appears live**: the engine deliberately keeps None
when the venue does not stamp an arrival price (`engine.py:409`, the comment says "Do NOT fall
back to decision_price"), and only `PaperBroker` / `PaperOptionsBroker` stamp it -- `CCXTBroker`
and `AlpacaBroker` never do.

The encoder writes it as JSON `null` (correct); the decoder does `float(row["arrival_price"])`,
and the `load_fills` guard only catches `(JSONDecodeError, KeyError, ValueError)` --
`float(None)` raises **`TypeError`**. `fills.jsonl` is append-only with no repair path, and
`daily_flow` calls `load_fills` unconditionally
=> **once one live fill is written, every later daily flow crashes, irreversibly.**

The domain layer was already right: `FillTCA.arrival_price` is annotated `float | None`, and the
four properties `arrival_known` / `delay_bps` / `trading_bps` / `is_bps` **all** handle None
explicitly. Only the decoder violates its own type.

The root cause is worth recording more than the bug: **the only broker fake is `PaperBroker`, and
it has capabilities the real adapters do not** (`set_mark` / `charge_fee` / an instantaneous
arrival stamp). So "the shape that only appears live" was never reached by any test -- this file
therefore constructs that shape explicitly, instead of using paper's shape once more.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from quant.core.types import OrderSide
from quant.execution.fill_log import append_fills, load_fills, measurable_fills
from quant.execution.tca import FillTCA


def _live_shaped_fill(arrival: float | None) -> FillTCA:
    """A **live-shaped** fill: when the venue does not stamp arrival, it is None."""
    return FillTCA(
        market="crypto.spot",
        symbol="BTC/USDT",
        side=OrderSide.BUY,
        qty=1.0,
        decision_price=100.0,
        arrival_price=arrival,
        fill_price=100.5,
        scenario="central",
        ts=datetime(2026, 1, 2, tzinfo=UTC),
    )


def test_a_fill_with_no_arrival_survives_the_round_trip(tmp_path: Path) -> None:
    """Core contract: whatever can be written must be readable back."""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None)], source="ccxt")

    (rec,) = load_fills(p)

    assert rec.fill.arrival_price is None
    assert rec.fill.fill_price == 100.5


def test_it_is_not_silently_dropped(tmp_path: Path) -> None:
    """Adding TypeError to the guard would also turn the previous test green -- but that would
    **silently drop the fill**. A live fill with no arrival is still a fill; dropping it would
    undercount fills and pollute the TCA sample size. The guard's job is "if the last line is
    corrupt, do not take the whole history with it", not "pretend a mis-decoded row is absent"."""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None), _live_shaped_fill(101.0)], source="ccxt")

    assert len(load_fills(p)) == 2


def test_one_unreadable_line_still_does_not_take_the_history(tmp_path: Path) -> None:
    """Existing contract must not regress: a truly corrupt line is still skipped, rather than
    the whole history vanishing."""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(100.2)], source="ccxt")
    with p.open("a", encoding="utf-8") as fh:
        fh.write('{"market": "x", "symbol"\n')  # torn last line

    assert len(load_fills(p)) == 1


def test_the_tca_layer_already_knows_what_to_do_with_a_missing_arrival() -> None:
    """Before fixing the decoder, confirm downstream will not crash next -- otherwise the crash
    is merely moved one step later.

    This also pins the domain semantics: with no arrival, delay is **not measurable** (reported
    as 0 and flagged unknown), while IS remains trustworthy, because it only needs the decision
    price and the fill price.
    """
    f = _live_shaped_fill(None)

    assert f.arrival_known is False
    assert f.delay_bps == 0.0  # unmeasured, not "zero delay"
    assert f.is_bps > 0  # decision -> fill, always measurable
    assert f.trading_bps > 0  # decision-price anchored; losing delay must not lose slippage


def test_a_paper_fill_reports_a_genuine_zero_delay_not_an_unknown_one() -> None:
    """Contrast: a paper fill is instantaneous, arrival == decision is a **real 0**.
    Conflating it with "unmeasured" is exactly what tca.py:56-58 explicitly refuses."""
    f = _live_shaped_fill(100.0)

    assert f.arrival_known is True
    assert f.delay_bps == 0.0

    # both have delay_bps of 0.0 but opposite meaning -- only arrival_known tells them apart
    assert _live_shaped_fill(None).delay_bps == f.delay_bps
    assert _live_shaped_fill(None).arrival_known != f.arrival_known


def test_measurable_is_about_the_source_not_the_arrival(tmp_path: Path) -> None:
    """A **live** fill missing arrival is still "measurable" (it comes from the venue, not from
    the slippage knob). Tying measurable to arrival would quietly drop live fills out of the cost
    inspection sample."""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None)], source="ccxt")

    assert len(measurable_fills(load_fills(p))) == 1
