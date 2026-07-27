"""sell-vol paper-forward replay (qs-y1na) — hermetic, on a synthetic chain store.

The load-bearing properties: re-running reproduces the track exactly (it is a derived
projection of an immutable snapshot log, not incremental state), and a day where nothing was
tradable is RECORDED with its reason rather than skipped — a track that silently omits its
no-trade days would read as continuous participation.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.papertrack.sellvol_forward import replay_forward


def _snapshot(day: str, *, underlying: float = 60000.0, dte_days: int = 7, wide: bool = False):
    ts = pd.Timestamp(f"{day}T08:30:00Z")
    expiry = ts + pd.Timedelta(days=dte_days)
    rows = []
    for strike in (58000.0, 60000.0, 62000.0):
        for right in ("C", "P"):
            mid = 0.02 + abs(strike - underlying) / underlying * 0.01
            half = mid * (0.40 if wide else 0.01)
            rows.append(
                {
                    "ts": ts,
                    "currency": "BTC",
                    "instrument": f"BTC-{expiry:%d%b%y}".upper() + f"-{int(strike)}-{right}",
                    "right": right,
                    "strike": strike,
                    "expiry": expiry,
                    "bid": mid - half,
                    "ask": mid + half,
                    "mark_price": mid,
                    "mark_iv": 55.0,
                    "underlying_price": underlying,
                    "open_interest": 10.0,
                    "volume": 1.0,
                }
            )
    return pd.DataFrame(rows)


def _store(tmp_path: Path, days: dict[str, pd.DataFrame]) -> Path:
    root = tmp_path / "lake"
    for day, frame in days.items():
        out = root / "raw" / "deribit_options" / "BTC" / day
        out.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(out / "083000.parquet", index=False)
    return root


def test_opens_a_straddle_then_holds_it(tmp_path: Path) -> None:
    root = _store(
        tmp_path,
        {"2026-07-01": _snapshot("2026-07-01"), "2026-07-02": _snapshot("2026-07-02")},
    )
    track = replay_forward(currency="BTC", root=root)
    assert len(track.days) == 2
    assert track.days[0].action.startswith("opened")
    assert track.days[0].n_positions == 2  # the call and the put
    assert track.days[1].action == "held"  # one straddle at a time
    assert track.days[0].margin_used > 0  # a short option consumes margin


def test_untradable_day_is_recorded_with_its_reason_not_skipped(tmp_path: Path) -> None:
    root = _store(tmp_path, {"2026-07-01": _snapshot("2026-07-01", wide=True)})
    track = replay_forward(currency="BTC", root=root, max_half_spread_pct=0.10)
    assert len(track.days) == 1
    assert track.days[0].action.startswith("no-trade")
    assert track.days[0].n_positions == 0


def test_replay_is_deterministic(tmp_path: Path) -> None:
    # the track is a derived projection of an immutable snapshot log: same input, same output
    root = _store(
        tmp_path,
        {"2026-07-01": _snapshot("2026-07-01"), "2026-07-02": _snapshot("2026-07-02")},
    )
    first = replay_forward(currency="BTC", root=root).to_frame()
    second = replay_forward(currency="BTC", root=root).to_frame()
    pd.testing.assert_frame_equal(first, second)


def test_missing_currency_yields_an_empty_track_not_a_crash(tmp_path: Path) -> None:
    track = replay_forward(currency="BTC", root=tmp_path / "nothing")
    assert track.days == [] and track.equity_curve.empty


def test_persisted_track_round_trips_and_rewrites_idempotently(tmp_path: Path) -> None:
    # the track is a DERIVED projection: re-running rewrites the same rows plus any new ones,
    # so a second persist must not corrupt or duplicate what a reader sees.
    from quant.papertrack.sellvol_forward import load_track, persist_track

    root = _store(
        tmp_path,
        {"2026-07-01": _snapshot("2026-07-01"), "2026-07-02": _snapshot("2026-07-02")},
    )
    store_root = tmp_path / "track"
    track = replay_forward(currency="BTC", root=root)

    persist_track(track, root=store_root, name="sellvol_btc")
    first = load_track("sellvol_btc", root=store_root)
    persist_track(replay_forward(currency="BTC", root=root), root=store_root, name="sellvol_btc")
    second = load_track("sellvol_btc", root=store_root)

    assert len(first) == 2
    pd.testing.assert_frame_equal(first, second)


def test_load_track_is_empty_before_the_first_run(tmp_path: Path) -> None:
    from quant.papertrack.sellvol_forward import load_track

    assert load_track("sellvol_btc", root=tmp_path / "nothing").empty
