"""replay_decisions — the qs-x8s7 evidence tool: a book's decision sequence and its comparator.

This is the blocking primitive for qs-jao4 / qs-wnok / qs-df69: each of those refactors a path
that eventually reaches a broker, and the acceptance criterion is "replay the SAME BookSpec on
the SAME panel before and after, and the decision sequence must match exactly." Returns are
deliberately never compared here — two wrong executions can average to the same P&L, but they
cannot both replay to the same (timestamp, weights) sequence unless they made the same decisions.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pandas as pd
import pytest

from quant.experiment.replay_decisions import (
    SHADOW_PANEL_FINGERPRINT,
    Decision,
    DecisionRecorder,
    DecisionSequence,
    DiffKind,
    MagnitudeBucket,
    PanelFingerprintMismatchError,
    diff_sequences,
    diff_shadow_replay,
    panel_fingerprint,
    read_jsonl,
    replay_decisions,
    write_jsonl,
)
from quant.papertrack import BookSpec, Schedule
from quant.strategy.contract import ENTRY_INSET, EXIT_INSET, SessionAnchor, session_moment


def _close_panel(n_days: int = 400) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    t = pd.RangeIndex(n_days)
    return pd.DataFrame(
        {
            "AAA": 100.0 + 0.05 * t,
            "BBB": 50.0 + 0.02 * t,
        },
        index=idx,
    )


def _warmup_blend(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str) -> dict | None:
    """Causal monthly blend that keeps warm-up ``None`` for the first 60 bars."""
    hist = panel["close"].loc[:asof]
    if len(hist) < 60:
        return None
    return {"AAA": 0.5, "BBB": 0.4}


def _fixed_blend(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str) -> dict:
    return {"AAA": 0.5, "BBB": 0.4}


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="synthetic_replay",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_warmup_blend,
        schedule=Schedule.monthly(),
        slippage_bps=1.0,
        expected_fee_bps=1.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


def _seq(
    decisions: tuple[Decision, ...], fingerprint: str = "fp-a", book: str = "b"
) -> DecisionSequence:
    return DecisionSequence(book=book, panel_fingerprint=fingerprint, decisions=decisions)


def _dec(day: str, weights: dict | None, field: str = "close") -> Decision:
    return Decision(moment_utc=pd.Timestamp(day, tz="UTC"), mark_field=field, weights=weights)


class TestReplayDecisions:
    def test_replay_is_deterministic_across_two_runs(self) -> None:
        spec = _spec()
        panel = {"close": _close_panel()}
        a = replay_decisions(spec, panel)
        b = replay_decisions(spec, panel)
        assert a == b

    def test_replay_records_a_decision_at_every_schedule_fire_including_warmup_none(self) -> None:
        spec = _spec()
        panel = {"close": _close_panel()}
        seq = replay_decisions(spec, panel)
        # The book fires monthly starting on the very first bar (Schedule.fires returns True
        # when prev_bar is None) -- so the warm-up months must show up as None-weighted
        # decisions, not be silently dropped the way track.py's wrows drops them.
        assert seq.decisions[0].weights is None
        assert any(d.weights is not None for d in seq.decisions)

    def test_replay_preserves_flatten_to_cash_distinct_from_none(self) -> None:
        def flatten_then_hold(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str):
            if field == "open":
                return {}  # flatten -- distinct from "keep" (None)
            return None

        spec = _spec(
            target_weights=flatten_then_hold,
            schedule=Schedule.daily(fields=("open", "close")),
            # ADR-0011 decision 3 (qs-ohjv): mark_fields is derived FROM moments now, never
            # hand-set — declare the two moments directly instead.
            moments=(
                session_moment("us.stock", SessionAnchor.OPEN, inset=EXIT_INSET),
                session_moment("us.stock", SessionAnchor.CLOSE, inset=ENTRY_INSET),
            ),
        )
        panel = {
            "open": _close_panel(5),
            "close": _close_panel(5),
        }
        seq = replay_decisions(spec, panel)
        opens = [d for d in seq.decisions if d.mark_field == "open"]
        closes = [d for d in seq.decisions if d.mark_field == "close"]
        assert all(d.weights == {} for d in opens)
        assert all(d.weights is None for d in closes)

    def test_replay_honors_explicit_dates_subset(self) -> None:
        spec = _spec(target_weights=_fixed_blend)
        panel = {"close": _close_panel()}
        full_dates = pd.bdate_range("2024-01-02", periods=400, tz="UTC")
        narrow = full_dates[300:320]
        seq = replay_decisions(spec, panel, dates=narrow)
        for d in seq.decisions:
            assert narrow[0] <= d.moment_utc <= narrow[-1]

    def test_moment_utc_is_always_tz_aware_utc(self) -> None:
        spec = _spec(target_weights=_fixed_blend)
        naive_idx = pd.bdate_range("2024-01-02", periods=10)
        panel = {"close": _close_panel(10).tz_localize(None)}
        panel["close"].index = naive_idx
        seq = replay_decisions(spec, panel)
        assert all(d.moment_utc.tzinfo is not None for d in seq.decisions)
        assert all(str(d.moment_utc.tzinfo) == "UTC" for d in seq.decisions)


class TestPanelFingerprint:
    def test_same_panel_same_fingerprint(self) -> None:
        panel = {"close": _close_panel(30)}
        assert panel_fingerprint(panel) == panel_fingerprint({"close": panel["close"].copy()})

    def test_a_single_changed_value_changes_the_fingerprint(self) -> None:
        panel_a = {"close": _close_panel(30)}
        panel_b = {"close": panel_a["close"].copy()}
        panel_b["close"].iloc[5, 0] += 1e-9
        assert panel_fingerprint(panel_a) != panel_fingerprint(panel_b)

    def test_replay_on_different_panels_yields_different_fingerprints(self) -> None:
        spec = _spec(target_weights=_fixed_blend)
        a = replay_decisions(spec, {"close": _close_panel(60)})
        b = replay_decisions(spec, {"close": _close_panel(61)})
        assert a.panel_fingerprint != b.panel_fingerprint


class TestDiffSequences:
    def test_identical_sequences_are_ok(self) -> None:
        decs = (_dec("2024-01-02", {"AAA": 0.5}), _dec("2024-02-01", {"AAA": 0.6}))
        a, b = _seq(decs), _seq(decs)
        diff = diff_sequences(a, b)
        assert diff.ok
        assert diff.kind is DiffKind.IDENTICAL

    def test_different_panel_fingerprints_are_rejected_not_diffed(self) -> None:
        decs = (_dec("2024-01-02", {"AAA": 0.5}),)
        a = _seq(decs, fingerprint="fp-1")
        b = _seq(decs, fingerprint="fp-2")
        with pytest.raises(PanelFingerprintMismatchError):
            diff_sequences(a, b)

    def test_length_mismatch_is_its_own_kind(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}), _dec("2024-02-01", {"AAA": 0.5})))
        diff = diff_sequences(a, b)
        assert not diff.ok
        assert diff.kind is DiffKind.LENGTH_MISMATCH
        assert diff.len_a == 1
        assert diff.len_b == 2

    def test_moment_set_mismatch_is_distinct_from_length_and_weight_mismatch(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        b = _seq((_dec("2024-01-03", {"AAA": 0.5}),))  # same length, different timepoint
        diff = diff_sequences(a, b)
        assert not diff.ok
        assert diff.kind is DiffKind.MOMENT_SET_MISMATCH
        assert diff.only_in_a == ((pd.Timestamp("2024-01-02", tz="UTC"), "close"),)
        assert diff.only_in_b == ((pd.Timestamp("2024-01-03", tz="UTC"), "close"),)

    def test_weight_mismatch_reports_first_divergence_and_global_max_deviation(self) -> None:
        a = _seq(
            (
                _dec("2024-01-02", {"AAA": 0.50000000001, "BBB": 0.4}),  # ~1e-11 drift
                _dec("2024-02-01", {"AAA": 0.5, "BBB": 0.4}),
                _dec("2024-03-01", {"AAA": 0.9, "BBB": 0.4}),  # big real change
            )
        )
        b = _seq(
            (
                _dec("2024-01-02", {"AAA": 0.5, "BBB": 0.4}),
                _dec("2024-02-01", {"AAA": 0.5, "BBB": 0.4}),
                _dec("2024-03-01", {"AAA": 0.5, "BBB": 0.4}),
            )
        )
        diff = diff_sequences(a, b)
        assert not diff.ok
        assert diff.kind is DiffKind.WEIGHT_MISMATCH
        # first divergence is the tiny 1e-11 drift at 01-02, not the big one at 03-01
        assert diff.first_divergence_moment == pd.Timestamp("2024-01-02", tz="UTC")
        assert diff.weights_a == {"AAA": 0.50000000001, "BBB": 0.4}
        assert diff.weights_b == {"AAA": 0.5, "BBB": 0.4}
        assert diff.changed_codes == ("AAA",)
        # but the reported max deviation is the LARGER one seen anywhere in the sequence,
        # so a human can tell "1e-11 reorder" from "an instrument really changed" at a glance.
        assert diff.max_abs_deviation == pytest.approx(0.4, abs=1e-9)

    def test_weight_atol_default_is_exact_equality(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5 + 1e-12}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        assert not diff_sequences(a, b).ok
        assert diff_sequences(a, b, weight_atol=1e-9).ok

    def test_none_vs_flatten_dict_is_a_real_divergence(self) -> None:
        """weights=None (keep current) and weights={} (flatten to cash) must never compare
        equal -- they are opposite trading decisions that happen to look empty."""
        a = _seq((_dec("2024-01-02", None),))
        b = _seq((_dec("2024-01-02", {}),))
        diff = diff_sequences(a, b)
        assert not diff.ok
        assert diff.kind is DiffKind.WEIGHT_MISMATCH

    def test_codes_present_in_only_one_side_count_as_changed(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5, "CCC": 0.1}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert not diff.ok
        assert "CCC" in diff.changed_codes


class TestMagnitudeBucket:
    """Triage classification (architect feedback, 2026-07-28): every SequenceDiff gets a
    magnitude_bucket so a human can tell "float reorder" from "real instrument change" from
    "structural mismatch" at a glance -- bucketing is informational ONLY, it never changes
    ``ok`` (any divergence, of any bucket, is still a failure)."""

    def test_identical_sequence_buckets_as_identical(self) -> None:
        decs = (_dec("2024-01-02", {"AAA": 0.5}),)
        diff = diff_sequences(_seq(decs), _seq(decs))
        assert diff.magnitude_bucket is MagnitudeBucket.IDENTICAL

    def test_length_mismatch_buckets_as_length_mismatch(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}), _dec("2024-02-01", {"AAA": 0.5})))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.LENGTH_MISMATCH

    def test_moment_set_mismatch_buckets_as_moment_set_mismatch(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        b = _seq((_dec("2024-01-03", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.MOMENT_SET_MISMATCH

    def test_tiny_numeric_drift_buckets_below_1e12(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5 + 1e-13}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert not diff.ok  # bucketing never grants a pass
        assert diff.magnitude_bucket is MagnitudeBucket.TINY

    def test_small_numeric_drift_buckets_between_1e12_and_1e6(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5 + 1e-9}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.SMALL

    def test_large_numeric_drift_buckets_above_1e6(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.9}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.LARGE

    def test_categorical_mismatch_buckets_as_codes_differ(self) -> None:
        a = _seq((_dec("2024-01-02", None),))
        b = _seq((_dec("2024-01-02", {}),))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.CODES_DIFFER

    def test_changed_instrument_set_buckets_as_codes_differ(self) -> None:
        a = _seq((_dec("2024-01-02", {"AAA": 0.5, "CCC": 0.1}),))
        b = _seq((_dec("2024-01-02", {"AAA": 0.5}),))
        diff = diff_sequences(a, b)
        assert diff.magnitude_bucket is MagnitudeBucket.CODES_DIFFER


class TestJsonlRoundtrip:
    def test_write_then_read_reconstructs_the_sequence_exactly(self, tmp_path: Path) -> None:
        decs = (
            _dec("2024-01-02", None),
            _dec("2024-02-01", {}),
            _dec("2024-03-01", {"AAA": 0.5, "BBB": 0.4}),
        )
        seq = _seq(decs, fingerprint="fp-xyz", book="mybook")
        path = tmp_path / "mybook.jsonl"
        write_jsonl(seq, path)
        loaded = read_jsonl(path)
        assert loaded == seq


class TestDecisionRecorder:
    """The sink :class:`~quant.strategy.shadow_recorder.ShadowRecorder`'s ``on_decision``
    callback is wired to (qs-x7u0) -- lives in this module (not ``quant.strategy``) so it can
    reuse ``Decision``/``write_jsonl`` directly; see the module docstring's "qs-x7u0 addendum"."""

    def test_record_appends_decisions_in_order(self) -> None:
        rec = DecisionRecorder(book="mybook")
        rec.record(pd.Timestamp("2024-01-02", tz="UTC"), "close", None)
        rec.record(pd.Timestamp("2024-01-03", tz="UTC"), "close", {"AAA": 0.5})

        seq = rec.sequence()
        assert seq.book == "mybook"
        assert seq.panel_fingerprint == SHADOW_PANEL_FINGERPRINT
        assert seq.decisions == (
            _dec("2024-01-02", None),
            _dec("2024-01-03", {"AAA": 0.5}),
        )

    def test_record_flushes_to_path_immediately_when_given_one(self, tmp_path: Path) -> None:
        """Durability: a crash after the Nth decision must not lose the first N-1 -- so every
        ``record()`` call, not just a final explicit flush, rewrites the file."""
        path = tmp_path / "shadow.jsonl"
        rec = DecisionRecorder(book="mybook", path=path)

        rec.record(pd.Timestamp("2024-01-02", tz="UTC"), "close", None)
        after_first = read_jsonl(path)
        assert len(after_first.decisions) == 1

        rec.record(pd.Timestamp("2024-01-03", tz="UTC"), "close", {"AAA": 0.5})
        after_second = read_jsonl(path)
        assert len(after_second.decisions) == 2
        assert after_second == rec.sequence()

    def test_flush_writes_the_full_sequence_to_an_explicit_path(self, tmp_path: Path) -> None:
        rec = DecisionRecorder(book="mybook")
        rec.record(pd.Timestamp("2024-01-02", tz="UTC"), "close", {"AAA": 0.5})
        path = tmp_path / "out.jsonl"
        returned = rec.flush(path)
        assert returned == path
        assert read_jsonl(path) == rec.sequence()

    def test_shadow_panel_fingerprint_never_collides_with_a_real_sha256_digest(self) -> None:
        """A real ``panel_fingerprint`` is always a 64-hex-char sha256 digest -- this sentinel
        must be neither, so it can never accidentally equal one."""
        assert len(SHADOW_PANEL_FINGERPRINT) != 64 or not all(
            c in "0123456789abcdef" for c in SHADOW_PANEL_FINGERPRINT
        )

    def test_diff_sequences_refuses_a_shadow_sequence_loudly(self) -> None:
        """Reaching for the WRONG comparator (``diff_sequences``, qs-x8s7) on a shadow sequence
        must fail loudly with ``PanelFingerprintMismatchError`` -- pointing a reader at
        ``diff_shadow_replay`` -- rather than silently comparing two things that were never
        measured over the same panel."""
        rec = DecisionRecorder(book="b")
        rec.record(pd.Timestamp("2024-01-02", tz="UTC"), "close", {"AAA": 0.5})
        replay = _seq(
            (_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="a-real-fingerprint", book="b"
        )

        with pytest.raises(PanelFingerprintMismatchError):
            diff_sequences(rec.sequence(), replay)


class TestDiffShadowReplay:
    """``diff_shadow_replay`` (qs-x7u0) -- the honestly weaker, cross-environment comparator.
    See ``quant.experiment.replay_decisions``'s "qs-x7u0 addendum" for why it compares by
    ``(moment_utc, mark_field)`` KEY instead of requiring the panel fingerprint or the full
    moment set to match the way ``diff_sequences`` does."""

    def test_identical_matching_moments_report_zero_divergence(self) -> None:
        shadow = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint=SHADOW_PANEL_FINGERPRINT)
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)

        assert report.matched == 1
        assert report.divergences == ()
        assert report.divergence_rate == 0.0
        assert report.only_in_shadow == ()
        assert report.only_in_replay == ()

    def test_a_real_weight_difference_at_a_shared_moment_is_reported(self) -> None:
        shadow = _seq((_dec("2024-01-02", {"AAA": 0.9}),), fingerprint=SHADOW_PANEL_FINGERPRINT)
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)

        assert report.matched == 1
        assert len(report.divergences) == 1
        assert report.divergence_rate == 1.0
        d = report.divergences[0]
        assert d.shadow_weights == {"AAA": 0.9}
        assert d.replay_weights == {"AAA": 0.5}
        assert d.max_abs_deviation == pytest.approx(0.4)

    def test_tiny_float_noise_within_the_default_tolerance_is_not_a_divergence(self) -> None:
        """Unlike ``diff_sequences``'s ``atol=0.0``, ``diff_shadow_replay`` defaults to a small
        non-zero tolerance -- see its docstring for why a live-feed panel and a stored-panel
        replay are not expected to be bit-identical even when both are "correct"."""
        shadow = _seq(
            (_dec("2024-01-02", {"AAA": 0.5 + 1e-12}),), fingerprint=SHADOW_PANEL_FINGERPRINT
        )
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)
        assert report.divergences == ()

    def test_moments_only_in_shadow_are_reported_not_treated_as_a_failure(self) -> None:
        """Expected shape for a book whose ``Schedule.freq`` fires less often than
        ``BookStrategy``'s daily clock timer (see the module docstring's "qs-x7u0 addendum"):
        shadow legitimately has MORE timepoints than an offline replay of the same window."""
        shadow = _seq(
            (
                _dec("2024-01-02", {"AAA": 0.5}),
                _dec("2024-01-03", {"AAA": 0.5}),
            ),
            fingerprint=SHADOW_PANEL_FINGERPRINT,
        )
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)

        assert report.matched == 1
        assert report.divergences == ()
        assert report.only_in_shadow == ((pd.Timestamp("2024-01-03", tz="UTC"), "close"),)
        assert report.only_in_replay == ()

    def test_moments_only_in_replay_are_reported_not_treated_as_a_failure(self) -> None:
        shadow = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint=SHADOW_PANEL_FINGERPRINT)
        replay = _seq(
            (
                _dec("2024-01-02", {"AAA": 0.5}),
                _dec("2024-01-03", {"AAA": 0.5}),
            ),
            fingerprint="fp-real",
        )

        report = diff_shadow_replay(shadow, replay)

        assert report.only_in_replay == ((pd.Timestamp("2024-01-03", tz="UTC"), "close"),)

    def test_divergence_rate_is_zero_with_nothing_matched_rather_than_raising(self) -> None:
        shadow = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint=SHADOW_PANEL_FINGERPRINT)
        replay = _seq((_dec("2024-02-01", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)

        assert report.matched == 0
        assert report.divergence_rate == 0.0

    def test_none_vs_dict_at_a_shared_moment_is_a_categorical_divergence(self) -> None:
        """A warm-up ``None`` on one side and a real rebalance on the other at the SAME moment
        is exactly the "stopped holding cash and started holding AAPL" case
        ``diff_sequences``'s own docstring calls out -- no numeric magnitude applies."""
        shadow = _seq((_dec("2024-01-02", None),), fingerprint=SHADOW_PANEL_FINGERPRINT)
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real")

        report = diff_shadow_replay(shadow, replay)

        assert len(report.divergences) == 1
        assert report.divergences[0].max_abs_deviation == float("inf")

    def test_different_books_are_refused_rather_than_silently_diffed(self) -> None:
        shadow = _seq(
            (_dec("2024-01-02", {"AAA": 0.5}),), fingerprint=SHADOW_PANEL_FINGERPRINT, book="book_a"
        )
        replay = _seq((_dec("2024-01-02", {"AAA": 0.5}),), fingerprint="fp-real", book="book_b")

        with pytest.raises(ValueError, match="different books"):
            diff_shadow_replay(shadow, replay)
