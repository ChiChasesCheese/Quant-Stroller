"""Panel-level data audit — the default read path's hard gate (qs-m74 hard guarantee).

`ohlcv_panels` is the canonical research entry; until now `audit_bars` was a manual step
callers had to remember. `audit_panels` audits the wide (date x code) panels themselves —
most importantly the **phantom-move detector** that catches an unadjusted split leaking into
a supposedly adjusted panel (the WMT 3:1 / MO spinoff class) at read time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import DataQualityError, Severity, audit_panels


def _panel(values: dict[str, list[float]], n: int) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    return pd.DataFrame(values, index=idx)


def test_clean_panel_passes() -> None:
    close = _panel({f"S{i}": list(100 + np.arange(30) * 0.1) for i in range(6)}, 30)
    rep = audit_panels({"close": close})
    assert rep.ok
    rep.raise_if_failed()  # no raise


def test_phantom_split_move_is_flagged() -> None:
    """A -66% one-day move in an *adjusted* panel means an unadjusted split leaked in."""
    good = list(100 + np.arange(30) * 0.1)
    bad = good.copy()
    bad[15] = bad[14] / 3.0  # 3:1 split not adjusted -> phantom -66%
    close = _panel({"WMTLIKE": bad, **{f"S{i}": good for i in range(5)}}, 30)
    rep = audit_panels({"close": close})
    assert not rep.ok
    names = [c.name for c in rep.checks if c.severity is Severity.FAIL]
    assert "panel_phantom_move" in names
    with pytest.raises(DataQualityError):
        rep.raise_if_failed()


def test_pit_mask_reentry_is_not_a_phantom_move() -> None:
    """qs-kuuy.4: a PIT-membership panel NaNs a name while it is out of the index; when it
    RE-ENTERS (higher, because it moved while out) the return across the mask gap is not a
    real one-day move. pandas' default (padding) pct_change fabricated a +100% phantom here —
    cn hs300+zz500 lit up every semi-annual rebalance. fill_method=None leaves it NaN."""
    n = 40
    good = list(100 + np.arange(n) * 0.1)
    reenter = good.copy()
    for i in range(10, 25):  # masked out of the index for 15 sessions
        reenter[i] = float("nan")
    for i in range(25, n):  # re-enters ~2x higher (it doubled while out)
        reenter[i] = 200 + (i - 25) * 0.1
    close = _panel({"REENTRANT": reenter, **{f"S{i}": good for i in range(5)}}, n)
    rep = audit_panels({"close": close})
    fails = [c.name for c in rep.checks if c.severity is Severity.FAIL]
    assert "panel_phantom_move" not in fails, "mask-gap re-entry must not be a phantom move"
    rep.raise_if_failed()  # no raise


def test_phantom_split_still_flagged_across_the_fix() -> None:
    """The fill_method=None fix must NOT weaken real detection: a genuine unadjusted split is a
    jump between two CONSECUTIVE traded (non-NaN) days, which padding never touched."""
    good = list(100 + np.arange(30) * 0.1)
    bad = good.copy()
    bad[15] = bad[14] / 2.0  # consecutive-day 2:1 unadjusted split -> -50%
    close = _panel({"SPLIT": bad, **{f"S{i}": good for i in range(5)}}, 30)
    rep = audit_panels({"close": close})
    assert "panel_phantom_move" in [c.name for c in rep.checks if c.severity is Severity.FAIL]


def test_nonpositive_and_all_nan_columns_flagged() -> None:
    good = list(100 + np.arange(30) * 0.1)
    neg = good.copy()
    neg[3] = -1.0
    close = _panel(
        {"NEG": neg, "DEAD": [float("nan")] * 30, **{f"S{i}": good for i in range(4)}}, 30
    )
    rep = audit_panels({"close": close})
    names = {c.name for c in rep.checks}
    assert "panel_nonpositive" in names and "panel_all_nan_columns" in names


def test_tiny_universe_warns_not_fails() -> None:
    close = _panel({"A": list(100 + np.arange(30) * 0.1)}, 30)
    rep = audit_panels({"close": close})
    sizes = [c for c in rep.checks if c.name == "panel_universe_size"]
    assert sizes and sizes[0].severity is Severity.WARN  # single name = selection-bias warning


# ---- qs-1i0: volume cross-validation of phantom moves ---------------------------
#
# A survivorship-free panel necessarily contains REAL >50% one-day moves (SIVB/FRC
# crashes, OXY/APA squeezes) — those trade enormous volume. An adjustment artifact
# (unadjusted split / spinoff step / delisting junk print) does not: volume that day
# is ordinary or missing. When a `volume` panel is present the phantom gate uses that
# fingerprint: spike-volume moves become an informational `panel_real_jump` WARN,
# no-volume steps stay FAIL. No volume panel -> behavior unchanged (conservative).


def _with_jump(n: int = 90, day: int = 60, ret: float = -0.6) -> list[float]:
    px = list(100 + np.arange(n) * 0.1)
    px[day] = px[day - 1] * (1.0 + ret)
    for i in range(day + 1, n):
        px[i] = px[day]  # stays at the new level (a step, like a real crash or a bad adjust)
    return px


def _flat_volume(n: int = 90, base: float = 1e6) -> list[float]:
    return [base] * n


def test_real_crash_with_volume_spike_is_warn_not_fail() -> None:
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    close = _panel({"SIVBLIKE": _with_jump(n, day), **{f"S{i}": good for i in range(5)}}, n)
    vol = {f"S{i}": _flat_volume(n) for i in range(5)}
    spike = _flat_volume(n)
    spike[day] = 15e6  # 15x the trailing median — the whole street is trading it
    vol["SIVBLIKE"] = spike
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    assert rep.ok  # no FAIL — the move is volume-corroborated as real
    names = {c.name: c.severity for c in rep.checks}
    assert names.get("panel_real_jump") is Severity.WARN
    assert names.get("panel_phantom_move") is Severity.OK


def test_no_volume_step_stays_fail() -> None:
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    close = _panel({"NBLLIKE": _with_jump(n, day, -0.55), **{f"S{i}": good for i in range(5)}}, n)
    vol = {c: _flat_volume(n) for c in close.columns}  # NO spike on the move day
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    assert not rep.ok
    fails = {c.name for c in rep.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" in fails


def test_missing_volume_panel_keeps_conservative_fail() -> None:
    n = 90
    good = list(100 + np.arange(n) * 0.1)
    close = _panel({"X": _with_jump(n), **{f"S{i}": good for i in range(5)}}, n)
    rep = audit_panels({"close": close})  # no volume panel at all
    assert not rep.ok  # exactly the pre-qs-1i0 behavior


def test_nan_volume_on_move_day_keeps_fail() -> None:
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    close = _panel({"X": _with_jump(n, day), **{f"S{i}": good for i in range(5)}}, n)
    vol = {c: _flat_volume(n) for c in close.columns}
    x = _flat_volume(n)
    x[day] = float("nan")  # cannot corroborate -> not exonerated
    vol["X"] = x
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    fails = {c.name for c in rep.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" in fails


def test_mixed_real_and_artifact_split_correctly() -> None:
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    close = _panel(
        {
            "REAL": _with_jump(n, day),
            "FAKE": _with_jump(n, day, -0.55),
            **{f"S{i}": good for i in range(4)},
        },
        n,
    )
    vol = {c: _flat_volume(n) for c in close.columns}
    spike = _flat_volume(n)
    spike[day] = 2e7
    vol["REAL"] = spike
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    assert not rep.ok  # FAKE still fails
    phantom = next(c for c in rep.checks if c.name == "panel_phantom_move")
    assert phantom.severity is Severity.FAIL
    assert "FAKE" in str(phantom.detail) and "REAL" not in str(phantom.detail)
    real = next(c for c in rep.checks if c.name == "panel_real_jump")
    assert "REAL" in str(real.detail)


def test_spike_threshold_is_configurable() -> None:
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    close = _panel({"X": _with_jump(n, day), **{f"S{i}": good for i in range(5)}}, n)
    vol = {c: _flat_volume(n) for c in close.columns}
    x = _flat_volume(n)
    x[day] = 4e6  # 4x median
    vol["X"] = x
    panels = {"close": close, "volume": _panel(vol, n)}
    assert audit_panels(panels, real_volume_spike=3.0).ok  # 4x >= 3x -> real
    assert not audit_panels(panels, real_volume_spike=5.0).ok  # 4x < 5x -> artifact


def test_exact_half_move_2for1_split_is_caught() -> None:
    # NBL 2013-05-29: 34.50 -> 17.25, EXACTLY -50% — a strict `>` threshold misses it
    n, day = 90, 60
    good = list(100 + np.arange(n) * 0.1)
    px = list(34.50 for _ in range(n))
    for i in range(day, n):
        px[i] = 17.25
    close = _panel({"NBL": px, **{f"S{i}": good for i in range(5)}}, n)
    vol = {c: _flat_volume(n) for c in close.columns}  # no spike: artifact
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    fails = {c.name for c in rep.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" in fails


# ---- qs-kuuy.5: broad survivorship-free universes -------------------------------
#
# A hand-picked basket and a broad small-cap universe cannot share the FAIL-on-any-
# uncorroborated-move premise. A broad, survivorship-free universe (BroadUSUniverse,
# 1737 names) has MANY legitimate >50% one-day moves that carry no 3x volume spike —
# IPO first days (no trailing baseline), COVID-class crashes (trailing volume already
# elevated), 3x-leveraged ETNs. Those scatter idiosyncratically across dates. A true
# unadjusted-split / spinoff LEAK is instead systematic: it clusters many names on the
# SAME corporate-action date. So above a breadth cutoff the gate FAILs only on a
# date-cluster (or a pervasive share) and downgrades scatter to a WARN — while a small
# basket, and any date-clustered leak, keep the hard FAIL.


def _broad_good(n: int, n_names: int, start: int = 0) -> dict[str, list[float]]:
    return {f"B{i}": list(100 + np.arange(n) * 0.1) for i in range(start, start + n_names)}


def test_broad_universe_scattered_moves_do_not_fail() -> None:
    """(a) A broad universe with legitimate >50% moves in DIFFERENT names on DIFFERENT dates,
    none volume-corroborated, must NOT FAIL — a scattered WARN at most."""
    n = 120
    values = _broad_good(n, 60)
    # 6 real crashes: distinct names, distinct dates, no volume spike (the real broad-universe
    # signature — none of these clusters on a single corporate-action date).
    for k, day in enumerate((20, 35, 50, 65, 80, 95)):
        col = f"B{k}"
        px = values[col].copy()
        px[day] = px[day - 1] * 0.4  # -60%
        for i in range(day + 1, n):
            px[i] = px[day]
        values[col] = px
    close = _panel(values, n)
    rep = audit_panels({"close": close})  # no volume panel — still must not conservative-FAIL
    assert rep.ok, [(c.name, c.severity) for c in rep.checks if c.severity is Severity.FAIL]
    names = {c.name: c.severity for c in rep.checks}
    assert names.get("panel_phantom_move") is Severity.OK
    assert names.get("panel_phantom_scattered") is Severity.WARN


def test_ipo_first_day_move_is_not_a_phantom() -> None:
    """(b) An IPO-style first-day >50% move (name lists late, no trailing history) must NOT be a
    phantom FAIL — it cannot be corroborated, so it is exempted, not conservatively failed."""
    n = 90
    good = list(100 + np.arange(n) * 0.1)
    ipo = [float("nan")] * n
    ipo[85] = 20.0  # first traded session
    ipo[86] = 33.0  # +65% on its second session — no trailing baseline exists yet
    for i in range(87, n):
        ipo[i] = 33.0
    close = _panel({"IPO": ipo, **{f"S{i}": good for i in range(5)}}, n)
    rep = audit_panels({"close": close})
    fails = {c.name for c in rep.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" not in fails
    assert rep.ok
    assert any(c.name == "panel_phantom_ipo_exempt" for c in rep.checks)


def test_clustered_systematic_leak_still_fails() -> None:
    """(c) A systematic leak — MANY names taking an uncorroborated >50% step on the SAME date —
    must still FAIL even in a broad universe: that is the vendor-adjustment-failure signature."""
    n, day = 120, 40
    values = _broad_good(n, 60)
    for k in range(8):  # 8 names all step down on the SAME date, no volume spike
        col = f"B{k}"
        px = values[col].copy()
        for i in range(day, n):
            px[i] = px[day - 1] * 0.4  # -60% step
        values[col] = px
    close = _panel(values, n)
    vol = {c: _flat_volume(n) for c in values}  # flat volume: nothing corroborated
    rep = audit_panels({"close": close, "volume": _panel(vol, n)})
    assert not rep.ok
    fails = {c.name for c in rep.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" in fails


def test_consecutive_day_split_in_a_basket_still_fails() -> None:
    """(d) The genuine unadjusted split — a jump between two CONSECUTIVE traded days on one name
    in a small basket — must still FAIL; the broad-universe carve-out never weakens this."""
    n = 30
    good = list(100 + np.arange(n) * 0.1)
    bad = good.copy()
    bad[15] = bad[14] / 2.0  # consecutive-day 2:1 unadjusted split -> -50%
    close = _panel({"SPLIT": bad, **{f"S{i}": good for i in range(5)}}, n)
    rep = audit_panels({"close": close})
    assert not rep.ok
    assert "panel_phantom_move" in {c.name for c in rep.checks if c.severity is Severity.FAIL}


# ---- qs-spuj §2.4: panel_field_basis_consistency (cross-field, unwaivable) -----------------
#
# qs-3qyx delivered the single-symbol version of this statistic (``ohlc_basis_consistency`` in
# ``audit_bars``); the cadence-invariant panel contract's §2.4 requires it at the PANEL shape a
# cadence-invariance comparison actually consumes (a Mapping[str, DataFrame], cross-symbol). The
# fixture below is the panel-shaped twin of ``tests/data/test_quality.py::test_basis_mismatch_
# fails`` — the exact SPY/QQQ/IWM/DIA ``.baseline_cache`` phantom-dividend failure mode, just one
# level up (many columns instead of one symbol's df).


def _basis_mismatch_columns(n: int, seed: int) -> tuple[list[float], list[float]]:
    """One column's (close, open) pair with open on the RAW as-traded basis while close is on a
    shrinking total-return-adjustment basis — the qs-3qyx phantom-dividend shape."""
    rng = np.random.default_rng(seed)
    raw_close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, n))
    factor = np.linspace(0.85, 1.0, n)  # oldest bars carry the most future-dividend folding
    adjusted_close = raw_close * factor
    open_ = np.empty(n)
    open_[0] = raw_close[0]
    open_[1:] = raw_close[:-1] * (1 + rng.normal(0.0, 0.001, n - 1))  # raw open, tiny real gap
    return adjusted_close.tolist(), open_.tolist()


def _basis_consistent_columns(n: int, seed: int) -> tuple[list[float], list[float]]:
    """One column's (close, open) pair on the SAME basis with only a genuine tiny overnight
    drift — must never trip the gate."""
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.01, n))
    open_ = np.empty(n)
    open_[0] = close[0]
    open_[1:] = close[:-1] * (1 + rng.normal(0.0004, 0.001, n - 1))
    return close.tolist(), open_.tolist()


def test_panel_field_basis_consistency_fails_on_mismatched_open_close() -> None:
    n = 1500
    bad_close, bad_open = _basis_mismatch_columns(n, seed=2)
    good_close, good_open = _basis_consistent_columns(n, seed=3)
    close = _panel({"BADBASIS": bad_close, "GOOD": good_close}, n)
    open_ = _panel({"BADBASIS": bad_open, "GOOD": good_open}, n)
    rep = audit_panels({"close": close, "open": open_})
    basis = next(c for c in rep.checks if c.name == "panel_field_basis_consistency")
    assert basis.severity is Severity.FAIL
    assert basis.detail["columns"] == ["BADBASIS"]
    assert not rep.ok
    with pytest.raises(DataQualityError):
        rep.raise_if_failed()


def test_panel_field_basis_consistency_passes_when_all_columns_agree() -> None:
    n = 1500
    close_a, open_a = _basis_consistent_columns(n, seed=4)
    close_b, open_b = _basis_consistent_columns(n, seed=5)
    close = _panel({"A": close_a, "B": close_b}, n)
    open_ = _panel({"A": open_a, "B": open_b}, n)
    rep = audit_panels({"close": close, "open": open_})
    basis = next(c for c in rep.checks if c.name == "panel_field_basis_consistency")
    assert basis.severity is Severity.OK
    rep.raise_if_failed()  # no raise — unwaivable check, but this fixture legitimately passes it


def test_panel_field_basis_consistency_is_ok_with_no_open_panel() -> None:
    """A close-only panel (no open field requested) has nothing cross-field to check — OK, not a
    false FAIL for a caller that never materialized ``open``."""
    close = _panel({"A": list(100 + np.arange(30) * 0.1)}, 30)
    rep = audit_panels({"close": close})
    basis = next(c for c in rep.checks if c.name == "panel_field_basis_consistency")
    assert basis.severity is Severity.OK


def test_max_abs_overnight_bias_kwarg_threads_through_to_the_panel_check() -> None:
    """``audit_panels``'s own ``max_abs_overnight_bias`` (symmetric to ``audit_bars``'s
    parameter of the same name) must actually reach ``_check_panel_field_basis_consistency``,
    not just sit on the signature unused. ``_basis_consistent_columns`` has a genuine ~4bps/day
    overnight drift — OK against the 0.005 (50bps) default, but a caller-supplied tighter
    threshold below that drift must flip it to FAIL; the caller-supplied threshold must be the
    one that actually governs, not the hardcoded default underneath it."""
    n = 1500
    close, open_ = _basis_consistent_columns(n, seed=4)
    close_panel = _panel({"A": close}, n)
    open_panel = _panel({"A": open_}, n)
    panels = {"close": close_panel, "open": open_panel}

    default_rep = audit_panels(panels)
    default_basis = next(c for c in default_rep.checks if c.name == "panel_field_basis_consistency")
    assert default_basis.severity is Severity.OK

    tight_rep = audit_panels(panels, max_abs_overnight_bias=0.0002)
    tight_basis = next(c for c in tight_rep.checks if c.name == "panel_field_basis_consistency")
    assert tight_basis.severity is Severity.FAIL
