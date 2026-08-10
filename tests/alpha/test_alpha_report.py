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
    """阶段一/三读投影,不读原始 ledger(qs-e1nu.23)。

    这两段原来直接筛 ``ledger[verdict == "PASS"]``,于是记分板已经判为 ``UNDECLARED`` 的行
    在同一份 markdown 里复活成「可部署 lead」。实测活账本上那一行是 ``top_overlay_rig``
    净 Sharpe **+1.01** —— ``research/top_overlay_e2e.py`` 自己标注为 look-ahead oracle、
    "never a result" 的行 —— 而阶段二的表里同一个 family 印着 UNDECLARED。两段走同一个
    ``ScoreboardResponse`` / 同一个 Streamlit tab,自相矛盾会同屏出现。
    """
    led = pd.DataFrame(
        [
            {  # 未申报的 overlay:比较性的主张,不说站哪侧就撑不起来 → 降级
                "exp_id": "rig_oracle",
                "family": "top_overlay_rig",
                "verdict": "PASS",
                "sharpe": 1.01,
                "market": "us.stock",
                "stack": "overlay",
                "arm": None,
                "n_trials": 5,
            },
            {  # 阳性对照:申报过的候选照旧上榜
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

    assert "top_overlay_rig" not in leads, "被投影降级的行不许在同一份报告里复活成 lead"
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
