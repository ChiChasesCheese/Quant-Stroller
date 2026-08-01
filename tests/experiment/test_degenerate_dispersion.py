"""爆仓账户的 Sharpe 不是 Sharpe(qs-e6wi)—— 它不该塑造零分布。

`family_history` 的第二个返回值是 family 已实测的**试验离散度**,DSR 用它估「搜索这么多次,
最好的一次能有多好」。它只有在每一行都是**同一个问题的一个答案**时才成立。

pod H 的 `long_vol` 臂在悲观成本档下净值被打到接近零,于是 mean/vol 报出 **-118.22** ——
近零净值除以近零波动。这一行把 sr_std 从 ~1 撑到 **17.577**,基准变成 **39.30**,
该方向上任何策略都永远过不了闸。**过度收费不只是把门槛抬高,它销毁信息**:family 永久死掉,
再也分不出真假。

但规则必须窄。设计时顺手试过「排除定义不同的路径」:把 `oi_slope`(-1.46)排除后
`cn_fut_carry` 的基准从 1.287 掉到 0.242,`tranche4` 的 1.150 会**从 REJECT 变 PASS**。
**那是洗试验数** —— 研究者确实试了三种 carry 定义并挑了最好的,那正是多重检验要收的费。
所以这里钉死的是「**不是测量**」(爆仓 / 波动≈0 / 非有限值),而**不是**「我觉得这是另一个问题」。
最后一条测试就是那个反例,专门防止实现时把规则放宽。
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import LedgerRoot, family_history, record


def _row(
    root: Path, exp_id: str, family: str, sharpe: float, n_trials: int = 1, **extra: object
) -> None:
    record(
        {"exp_id": exp_id, "family": family, "sharpe": sharpe, "n_trials": n_trials, **extra},
        root=LedgerRoot.scratch(root),
    )


def test_a_ruined_book_does_not_shape_the_dispersion(tmp_path: Path) -> None:
    """pod H 的形状:一行 -118 不该决定整个 family 的零分布。"""
    for i, s in enumerate([0.4, 0.6, 0.5, 0.7]):
        _row(tmp_path, f"ok{i}", "fam", s)
    _row(tmp_path, "ruined", "fam", -118.22)

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert sr_std is not None
    assert sr_std < 1.0, f"a single ruined book still dominates the dispersion: {sr_std}"


def test_the_ruined_run_is_still_charged_as_a_trial(tmp_path: Path) -> None:
    """**这条是契约的核心**:搜索发生了就要计费。排除只针对离散度,绝不针对计费——
    否则修一个过度收费的 bug 会顺手造出一个少收费的 bug。"""
    for i, s in enumerate([0.4, 0.6, 0.5]):
        _row(tmp_path, f"ok{i}", "fam", s)
    without = family_history(LedgerRoot.scratch(tmp_path), "fam")[0]

    _row(tmp_path, "ruined", "fam", -118.22)
    with_ruined = family_history(LedgerRoot.scratch(tmp_path), "fam")[0]

    assert with_ruined == without + 1


def test_a_non_finite_sharpe_is_treated_the_same(tmp_path: Path) -> None:
    """净值归零的另一种表现是 inf/nan;同一个成因,同一个处理。"""
    for i, s in enumerate([0.4, 0.6, 0.5]):
        _row(tmp_path, f"ok{i}", "fam", s)
    _row(tmp_path, "blew_up", "fam", float("inf"))

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert sr_std is not None and sr_std < 1.0


def test_an_explicitly_ruined_row_is_excluded_even_at_a_plausible_sharpe(tmp_path: Path) -> None:
    """幅度不是唯一判据。pod 自己就知道 book 爆了(`ruined: True`),而一个爆仓账户即使
    Sharpe 看着正常也不是一次有效测量——信息已经存在,只是以前没被用上。"""
    for i, s in enumerate([0.40, 0.42, 0.41]):
        _row(tmp_path, f"ok{i}", "fam", s)
    tight = family_history(LedgerRoot.scratch(tmp_path), "fam")[1]

    _row(tmp_path, "ruined_but_plausible", "fam", 3.0, degenerate=True)
    after = family_history(LedgerRoot.scratch(tmp_path), "fam")[1]

    assert after == tight, "an explicitly ruined row still moved the dispersion"


def test_a_family_of_only_degenerate_rows_reports_no_dispersion(tmp_path: Path) -> None:
    """排除之后不足三行 ⇒ 离散度不可估,必须是 None 而不是一个编出来的数字。"""
    for i in range(4):
        _row(tmp_path, f"bad{i}", "fam", -118.0 - i)

    n, sr_std = family_history(LedgerRoot.scratch(tmp_path), "fam")

    assert n == 4  # still charged
    assert sr_std is None


def test_genuinely_different_attempts_must_still_count(tmp_path: Path) -> None:
    """**反例,防止实现时把规则放宽。**

    `cn_fut_carry` 的形状:三种**不同的 carry 定义**,其中一种测出 -1.46。那是一次真实的
    尝试,研究者试过它并挑了更好的——正是多重检验要收的费。排除它会让 tranche4 从 REJECT
    变 PASS,那是洗试验数。所以一个幅度正常的负 Sharpe **必须**留在离散度里。
    """
    _row(tmp_path, "hist", "cn_fut_carry", 0.666)
    _row(tmp_path, "tranche", "cn_fut_carry", 1.151)
    _row(tmp_path, "slope", "cn_fut_carry", -1.460)

    _, sr_std = family_history(LedgerRoot.scratch(tmp_path), "cn_fut_carry")

    assert sr_std is not None
    assert sr_std > 1.0, (
        "the -1.46 alternative was excluded — that is laundering the trial count, not "
        "repairing a broken number"
    )
