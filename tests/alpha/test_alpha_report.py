"""quant.experiment.report.staged_alpha_report — ledger -> staged Markdown report.

The report is the human-facing end of the automated funnel: it turns the append-only
ledger into a phased narrative (universe/coverage -> per-market verdicts -> confirmed
leads) that regenerates deterministically from committed artifacts. Pure function over
a ledger DataFrame so it is testable with no filesystem or network.
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.report import staged_alpha_report


def _ledger() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "exp_id": "a26_mom_cn",
                "family": "a26_mom",
                "verdict": "REJECT",
                "sharpe": 0.34,
                "market": "cn.stock",
                "gate_deflated_sharpe": "fail",
                "n_trials": 133,
            },
            {
                "exp_id": "a26_mom_us",
                "family": "a26_mom",
                "verdict": "PASS",
                "sharpe": 0.72,
                "market": "us.stock",
                "gate_deflated_sharpe": "ok",
                "n_trials": 133,
            },
            {
                "exp_id": "a26_rev_cn",
                "family": "a26_rev",
                "verdict": "REJECT",
                "sharpe": 0.10,
                "market": "cn.stock",
                "gate_deflated_sharpe": "fail",
                "n_trials": 133,
            },
        ]
    )


def test_report_headlines_confirmed_lead() -> None:
    md = staged_alpha_report(_ledger())
    assert "a26_mom" in md
    assert "0.72" in md  # the passing Sharpe surfaces
    # a confirmed lead (PASS and Sharpe >= 0.5) must be called out distinctly
    assert "确认" in md or "lead" in md.lower()


def test_report_counts_and_is_deterministic() -> None:
    led = _ledger()
    a, b = staged_alpha_report(led), staged_alpha_report(led)
    assert a == b  # deterministic
    assert "3" in a  # three experiments recorded


def test_report_annotates_with_candidate_sources() -> None:
    cands = [{"id": "mom", "name": "Momentum", "source": "paper: X 2026", "mechanism": "drift"}]
    md = staged_alpha_report(_ledger(), candidates=cands)
    assert "paper: X 2026" in md or "Momentum" in md


def test_empty_ledger_is_graceful() -> None:
    md = staged_alpha_report(pd.DataFrame())
    assert isinstance(md, str) and len(md) > 0


def test_a_demoted_row_is_never_announced_as_a_deployable_lead() -> None:
    """Phases 1/3 read the projection, not the raw ledger (qs-e1nu.23).

    These two sections used to filter ``ledger[verdict == "PASS"]`` directly, so a row the
    scoreboard had already judged ``UNDECLARED`` was resurrected in the same markdown as a
    "deployable lead". On the live ledger that row was ``top_overlay_rig`` with net Sharpe
    **+1.01** -- a row ``research/top_overlay_e2e.py`` itself labels a look-ahead oracle,
    "never a result" -- while the phase-2 table printed UNDECLARED for the same family. Both
    sections go through the same ``ScoreboardResponse`` / the same Streamlit tab, so the
    contradiction would appear on one screen.
    """
    led = pd.DataFrame(
        [
            {  # undeclared overlay: a comparative claim needs a side -> demoted
                "exp_id": "rig_oracle",
                "family": "top_overlay_rig",
                "verdict": "PASS",
                "sharpe": 1.01,
                "market": "us.stock",
                "stack": "overlay",
                "arm": None,
                "n_trials": 5,
            },
            {  # positive control: a declared candidate is still listed as before
                "exp_id": "real_us",
                "family": "a26_mom",
                "verdict": "PASS",
                "sharpe": 0.72,
                "market": "us.stock",
                "stack": "alpha",
                "arm": "strategy",
                "n_trials": 5,
            },
        ]
    )
    md = staged_alpha_report(led)
    leads = md.split("## 阶段三 · 可部署 lead", 1)[1]

    assert "top_overlay_rig" not in leads, "a demoted row must not be resurrected as a lead"
    assert "1.01" not in leads
    assert "a26_mom" in leads and "+0.72" in leads
    assert "通过双闸门(PASS):**1** 族" in md
    assert "可部署 lead**:**1** 族" in md


def test_market_derivation_handles_mixed_native_and_nan() -> None:
    """A ledger where new rows carry the market column but old rows have it as NaN
    (union_by_name) must classify BOTH: NaN falls back to exp_id parsing, not the
    literal string 'nan'. Regression for the mixed-ledger misclassification."""
    from quant.experiment.report import _markets

    led = pd.DataFrame(
        [
            {"exp_id": "af_cn_af_reversal_ab12", "market": None},  # NaN -> parse "cn"
            {"exp_id": "af_us_af_skew_cd34", "market": "us.stock"},  # native
            {"exp_id": "a26_momentum_12_1_crypto", "market": float("nan")},  # NaN suffix -> crypto
        ]
    )
    got = list(_markets(led))
    assert got == ["cn.stock", "us.stock", "crypto.spot"]
