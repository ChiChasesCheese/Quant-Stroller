from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import scoreboard


def _row(exp: str, fam: str, verdict: str, sharpe: float, dsr: str = "ok", n: int = 1) -> dict:
    return {
        "exp_id": exp,
        "family": fam,
        "verdict": verdict,
        "sharpe": sharpe,
        "n_trials": n,
        "gate_data_quality": "ok",
        "gate_truncation_invariance": "ok",
        "gate_deflated_sharpe": dsr,
        "gate_crowding": "ok",
    }


def test_scoreboard_keeps_best_per_family_sorted_desc() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("a2", "fx_value", "REJECT", 0.30, dsr="fail"),  # weaker run of same family
            _row("b1", "fx_carry", "REJECT", 0.28, dsr="fail"),
        ]
    )
    sb = scoreboard(led)
    assert list(sb["family"]) == ["fx_value", "fx_carry"]  # sorted by best sharpe desc
    assert sb.iloc[0]["sharpe"] == 0.61  # best run of fx_value, not the 0.30 one
    assert dict(zip(sb["family"], sb["n_runs"], strict=False))["fx_value"] == 2  # counts all runs


def test_scoreboard_blocked_by_names_the_failing_gate() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("b1", "dc_fx", "REJECT", -1.2, dsr="fail"),
        ]
    )
    sb = scoreboard(led).set_index("family")
    assert sb.loc["fx_value", "blocked_by"] == "-"  # a PASS is blocked by nothing
    assert sb.loc["dc_fx", "blocked_by"] == "deflated_sharpe"  # names the gate that killed it


def test_scoreboard_summary_counts_pass_rate() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("b1", "fx_carry", "REJECT", 0.28, dsr="fail"),
            _row("c1", "dc_fx", "REJECT", -1.2, dsr="fail"),
        ]
    )
    sb = scoreboard(led)
    passed = (sb["verdict"] == "PASS").sum()
    assert passed == 1 and len(sb) == 3  # 1 of 3 families cleared — the multiple-testing reality


def test_infer_market_unambiguous_prefixes_only() -> None:
    from quant.experiment.ledger import infer_market

    assert infer_market("fx_value") == "fx.spot"
    assert infer_market("fx_carry") == "fx.spot"
    assert infer_market("crypto_xs_momentum") == "crypto.spot"
    assert infer_market("dc_crypto") == "crypto.spot"
    assert infer_market("dc_fx") == "fx.spot"
    # ambiguous names stay blank — a wrong market label is worse than an empty one
    assert infer_market("bab") == ""
    assert infer_market("capstone") == ""


def test_scoreboard_always_has_market_and_segments_by_it() -> None:
    rows = [
        _row("a1", "fx_value", "PASS", 0.61),
        _row("b1", "crypto_xs_momentum", "REJECT", 0.30, dsr="fail"),
        _row("c1", "bab", "REJECT", 0.10, dsr="fail"),
    ]
    rows[2]["market"] = "us.stock"  # one row recorded its market explicitly
    led = pd.DataFrame(rows)
    sb = scoreboard(led)
    assert "market" in sb.columns
    m = dict(zip(sb["family"], sb["market"], strict=False))
    assert m["fx_value"] == "fx.spot"  # legacy row backfilled from family prefix
    assert m["crypto_xs_momentum"] == "crypto.spot"
    assert m["bab"] == "us.stock"  # explicit market wins, no backfill needed
    # within one stack the table reads as market-segmented blocks
    alpha = sb[sb["stack"] == "alpha"]
    assert list(alpha["market"]) == sorted(alpha["market"])


def test_scoreboard_explicit_market_not_overwritten_by_inference() -> None:
    rows = [_row("a1", "fx_value", "PASS", 0.61)]
    rows[0]["market"] = "cn.stock"  # hypothetical: same family re-run on another market
    led = pd.DataFrame(rows)
    sb = scoreboard(led)
    assert sb.iloc[0]["market"] == "cn.stock"


def test_scoreboard_collapses_registered_family_aliases() -> None:
    """qs-dgj: mvt_mom ≡ macro_vol_target_momentum → one scoreboard row (canonical)."""
    # This family name backfills to stack=overlay, and an overlay's verdict is comparative: a row
    # that does not declare arm is downgraded as "undeclared" (qs-e1nu.23). This test is about alias
    # normalization, so the fixture states outright that it is a candidate.
    rows = [
        _row("a1", "mvt_mom", "REJECT", 0.40, dsr="fail"),
        _row("a2", "macro_vol_target_momentum", "PASS", 0.80),
    ]
    for r in rows:
        r["arm"] = "strategy"
    led = pd.DataFrame([*rows, _row("b1", "fx_value", "PASS", 0.50)])
    sb = scoreboard(led).set_index("family")
    assert "mvt_mom" not in sb.index
    assert "macro_vol_target_momentum" in sb.index
    assert sb.loc["macro_vol_target_momentum", "sharpe"] == 0.80
    assert sb.loc["macro_vol_target_momentum", "n_runs"] == 2
    assert sb.loc["macro_vol_target_momentum", "aliases"] == "mvt_mom"
    assert sb.loc["fx_value", "aliases"] == "-"
