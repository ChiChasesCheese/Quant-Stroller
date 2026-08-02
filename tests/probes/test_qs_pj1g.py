"""一条能移动 DSR 离散度的 ledger 行,却不付累计试验费(qs-pj1g)。

`gate_book` 是 `run_experiment` 之外的**第二个判决生产者**,直接抵触 ADR-0004。它自己算
verdict(只跑 DSR + 分散度两个闸)并 `record()` 落库,写进去的是 `verdict` / `sharpe` /
`gate_*`,**没有** `n_trials_effective*`,而且全程不调 `family_history`。

于是同一行数据在下游被**非对称**地消费:

* `_realized_dispersion` 读它的 `sharpe` —— 它**参与**决定这条 family 的 DSR 基准;
* `_cumulative_trials` 认不出它(既无 `n_trials_effective` 也无 `n_trials`)—— 它对
  累计计费**贡献 0**。

一条不付试验费却能移动基准的行,方向是可两头走的:它既能靠一个漂亮的 sharpe 压低离散度、
把基准拉下来,也能像 pod H 那样一行 -118.22 把基准推到 39.30。刚收尾的计费完整性 epic
(`unpromoted_charges` / `pod_verdicts_without_ledger`)堵的是另外两个入口,这是第三个。

探针钉的是**不变量**而不是实现:*任何能移动离散度的行,都必须被计费*。这样即使日后
`gate_book` 改走别的路径,只要它还写 ledger,这条就仍然成立。

**已修复(2026-08-02)**:`gate_book` 在建闸**之前**调 `family_history` 付费,并把
`n_trials` / `n_trials_effective` / `n_trials_effective_scope` 三列写进行里 —— 与
`run_experiment` 同一套约定。ADR-0004 说判决只应来自一个地方;在收敛到那一步之前,
第二个生产者至少得结同一笔账。xfail 标记随之摘除,探针转为永久回归守卫。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.book import gate_book
from quant.experiment.ledger import family_history

_FAMILY = "probe_qs_pj1g_book"


def _pods() -> dict[str, pd.Series]:
    """两条低相关的 pod 收益 —— 够 allocate/gate 跑通,数值本身不参与断言。"""
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    return {
        "a": pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx),
        "b": pd.Series(rng.normal(0.0003, 0.012, len(idx)), index=idx),
    }


def _book_row(root: Path, *, n_trials: int = 5) -> None:
    gate_book(
        _pods(),
        n_trials=n_trials,
        window=60,
        family=_FAMILY,
        ledger_root=root,
        exp_id="probe_qs_pj1g",
    )


def test_a_book_verdict_pays_the_cumulative_charge(tmp_path: Path) -> None:
    """核心契约:搜索发生了,就必须记在这条 family 的账上。"""
    _book_row(tmp_path, n_trials=5)

    prior_trials, _ = family_history(tmp_path, _FAMILY)

    assert prior_trials >= 5


def test_that_same_row_does_move_the_dispersion_positive_control(tmp_path: Path) -> None:
    """阳性对照 —— 也是这条 bug 的**要害**。

    同一行**确实**被离散度那一侧读到了。若它两侧都看不见,那只是一行惰性数据,不值得立票;
    正因为它一侧有票、另一侧免单,才是活的隐患。这条同时保证上面那条红的原因是「没计费」,
    而不是「这行根本没写进去」。

    行数不能少于 3:``_realized_dispersion`` 在 ``len(kept) >= 3`` 之前返回 ``None``。
    这条对照最初只写了两行,于是它测到的是那个阈值而不是 book 行的可见性 —— 同一类错误
    正是 qs-ge8a 被撤回的原因。

    修复后这条钉住的是**两侧一致**:同一批行既定得出基准,也付得出账。修复前它钉的是
    ``prior_trials == 0``(即那条非对称本身),现在那个数是 15。
    """
    for i in range(3):
        gate_book(
            _pods(),
            n_trials=5,
            window=60,
            family=_FAMILY,
            ledger_root=tmp_path,
            exp_id=f"probe_qs_pj1g_{i}",
        )

    prior_trials, dispersion = family_history(tmp_path, _FAMILY)

    assert dispersion is not None  # 三行纯 book 行 -> 基准被它们决定
    assert prior_trials >= 15  # ...而现在它们也确实付了账(3 行 x 5 次试验)


def test_the_counter_itself_works_positive_control(tmp_path: Path) -> None:
    """第二个阳性对照:计费器本身是好的 —— 一条带 n_trials 的普通行会被算进去。

    没有这一条,上面那条红可能是因为 `family_history` 在空目录/新 family 上恒返回 0,
    那样探针就一直在量别的东西(qs-ge8a 的教训)。
    """
    from quant.experiment.ledger import record

    record(
        {"exp_id": "probe_plain", "family": _FAMILY, "verdict": "REJECT", "n_trials": 5},
        root=tmp_path,
    )

    prior_trials, _ = family_history(tmp_path, _FAMILY)

    assert prior_trials >= 5
