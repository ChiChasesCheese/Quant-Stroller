"""同一本 book 被记了多次、收费各不相同,记分板呈现最便宜的那一次(qs-e1nu.34)。

PR #662(qs-e1nu.23)掩掉了「没申报 arm」的冒名行。这是同一形状的第二个洞,而且**申报与否
都躲不掉**:DSR 的计费边界是 ``family``,而 ``family=`` 是调用点上的一个自由字符串。把一条
臂换个 family 名,``family_history`` 就归零重新计费;同一本 book 于是能同时以 PASS 和 REJECT
两种身份留在账上,而 ``scoreboard`` 只呈现收费最轻的那一支。

主账(478 行)里这件事发生过两次,两次都进了 origin/main 的 PASS 榜:

* Sharpe ``0.609106`` 有四行,同一本 book —— ``fx_value_full_nt2``(n_trials=2,**PASS**)、
  ``fx_value_full_nt3``(3,REJECT)、``sleeve_fx_value``(4,REJECT)、``fx_value_sweep_3``
  (9,REJECT)。exp_id 里的 ``nt2``/``nt3`` 就是 n_trials 本身:有人对闸做了一次敏感性
  分析,两个分支都入了账,记分板把过闸的那一支当成了 family 成绩。
* Sharpe ``2.6454556481331659``(17 位有效数字逐位相同)有两行 —— ``podM_synthetic_ewbench``
  (family ``cn_ew_bench``,累计收费 1,**PASS**)与 ``podM_synthetic_dose_top2pct``
  (family ``cn_billboard_screen``,累计收费 48,REJECT)。``ts_n_obs`` / ``ts_beta`` /
  ``ts_alpha_sharpe`` / ``ts_cagr`` / ``ts_max_drawdown`` / ``lookback`` / ``holding`` /
  ``market`` / ``stack`` / ``arm`` 全部逐字段相同,唯一的差别就是 family 名。这是 ledger
  无意中给自己跑的一次对照实验:只动一个变量,判决翻面。

为什么这是缺陷而不是口味问题:``family_history`` 的契约明写「绝不放宽」(never-lenient,
见 :func:`quant.experiment.ledger._cumulative_trials` 与 ADR-0009)。当账上同时存在同一本
book 的高收费 REJECT 与低收费 PASS 时,**诚实的那一支是高收费的那支**;把低收费的一支报成
family 成绩,正是这个模块唯一不许走的方向。

修的是投影不是日志(ADR-0004 动投影不动日志):两行都留在 append-only 日志里,
``scoreboard`` 不许只呈现便宜的那一支。

探针用合成 ledger —— 主张是关于**记分板机制**的,不是关于主账里那六行具体数据的
(``tests/conftest.py`` 也已把 ``$QUANT_LEDGER`` 指向 tmp,测试读不到开发者主账)。
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.experiment.ledger import scoreboard

#: 同一本 book 的判别键必须是**数字身份**而不是名字:这两行的 Sharpe 逐位相同、样本长度相同。
#: 取自主账真实的那一对(podM_synthetic_ewbench / podM_synthetic_dose_top2pct)。
_SHARPE = 2.6454556481331659
_N_OBS = 450

_CHEAP_FAMILY = "probe_e1nu34_cheap"  # 新 family,历史归零 -> 收费 1 -> PASS
_HONEST_FAMILY = "probe_e1nu34_honest"  # 老 family,兄弟臂已把它收到 48 -> REJECT
_UNRELATED_FAMILY = "probe_e1nu34_unrelated"  # 真·独立的一本 book


def _rows(*, duplicated: bool) -> pd.DataFrame:
    """一本 book 记两次,收费不同、判决相反;外加一本无关的真 PASS 作对照。

    ``duplicated=False`` 时把便宜那行的数字挪开一点,它就**不再是同一本 book** —— 用来证明
    探针量的是「重复」,不是「凡 PASS 皆可疑」。
    """
    cheap_sharpe = _SHARPE if duplicated else _SHARPE - 0.5
    cheap_obs = _N_OBS if duplicated else _N_OBS + 700
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_e1nu34_ewbench",
                "family": _CHEAP_FAMILY,
                "verdict": "PASS",
                "sharpe": cheap_sharpe,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": cheap_obs,
                "n_trials": 1,
                "n_trials_effective": 1,
            },
            {
                "exp_id": "probe_e1nu34_dose_top2pct",
                "family": _HONEST_FAMILY,
                "verdict": "REJECT",
                "sharpe": _SHARPE,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": _N_OBS,
                "n_trials": 12,
                "n_trials_effective": 48,
            },
            {
                "exp_id": "probe_e1nu34_genuine",
                "family": _UNRELATED_FAMILY,
                "verdict": "PASS",
                "sharpe": 0.606,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 13412,
                "n_trials": 1,
                "n_trials_effective": 3,
            },
        ]
    )


def _verdict_of(board: pd.DataFrame, family: str) -> str:
    return str(board.loc[board["family"] == family, "verdict"].iloc[0])


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.34: 同一本 book 的低收费 PASS 与高收费 REJECT 同时在账上,记分板报 PASS",
)
def test_a_book_rejected_at_a_higher_charge_is_not_reported_as_a_pass_elsewhere() -> None:
    """核心契约:同一本 book 在账上的**最诚实**收费决定它的呈现,而不是最便宜的那次。

    两行记的是同一本 book(Sharpe 逐位相同、样本长度相同),一行收费 1 报 PASS、一行收费 48
    报 REJECT。``family_history`` 的 never-lenient 契约说高收费那支才是诚实的,所以便宜那支
    不该以 PASS 的身份出现在榜上。
    """
    board = scoreboard(_rows(duplicated=True))

    assert _verdict_of(board, _CHEAP_FAMILY) != "PASS"


def test_the_two_rows_really_are_one_book_positive_control() -> None:
    """阳性对照一:钉住 fixture 本身 —— 这确实是同一本 book,不是两本长得像的。

    没有这一条,上面那条红可能只是「我构造错了」。逐位相等 + 样本长度相等,是主账里那一对
    真实行的判别方式。
    """
    rows = _rows(duplicated=True)
    cheap = rows[rows["family"] == _CHEAP_FAMILY].iloc[0]
    honest = rows[rows["family"] == _HONEST_FAMILY].iloc[0]

    assert repr(float(cheap["sharpe"])) == repr(float(honest["sharpe"]))
    assert int(cheap["ts_n_obs"]) == int(honest["ts_n_obs"])
    assert int(cheap["n_trials_effective"]) < int(honest["n_trials_effective"])


def test_scoreboard_does_report_pass_for_a_book_with_no_cheaper_twin_positive_control() -> None:
    """阳性对照二:这道判据必须**能答对** —— 一本没有重复的真 PASS 仍然要报 PASS。

    一个把所有 PASS 都判掉的检测器和没有检测器是一回事(README 里 qs-ge8a 那个「从来没有
    能力答对的探测器」)。
    """
    board = scoreboard(_rows(duplicated=True))

    assert _verdict_of(board, _UNRELATED_FAMILY) == "PASS"


def test_a_merely_similar_book_is_not_a_duplicate_positive_control() -> None:
    """阳性对照三:判据要盯的是「同一本」,不是「差不多」。

    把便宜那行的 Sharpe 和样本长度挪开,它就是一本独立的 book,报 PASS 是对的 —— 这条今天
    就绿,并且在修好之后必须**继续**绿,否则修法收得太宽。
    """
    board = scoreboard(_rows(duplicated=False))

    assert _verdict_of(board, _CHEAP_FAMILY) == "PASS"
