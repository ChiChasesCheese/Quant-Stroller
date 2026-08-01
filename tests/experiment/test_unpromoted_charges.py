"""未提升的计费必须被检出(qs-rl86)—— 让「静默漏收费」变成红灯。

`family_history` 的设计是**刻意**的:scratch ledger 读取时会合并 canonical(所以 sandbox 试跑
不会**少付**已有历史的账),但反方向 —— 让 scratch 自己的搜索对未来的 canonical 运行可见 ——
必须走显式的 `promote_scratch`,「绝不隐式」。

那个决定本身没问题,坏的是**漏做它不会产生任何提示**:pod H 的 45 次搜索就这样只活在 pod 私有
ledger 里,而后来任何在 canonical 上跑同一 family 的人读到 prior=0,**拿到一个建立在过低闸上
的、看起来很正常的 PASS**。收费太多是吵闹的(什么都过不了,你会去查),收费太少是静默的。

所以这里测的不是「计费是否自动」,而是「**漏掉的计费是否可被发现**」。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.experiment.ledger import LedgerRoot, record, unpromoted_charges


def _write(root: Path, exp_id: str, family: str, n_trials: int) -> None:
    record(
        {
            "exp_id": exp_id,
            "family": family,
            "n_trials": n_trials,
            "sharpe": 0.5,
            "verdict": "REJECT",
        },
        root=LedgerRoot.scratch(root),
    )


def test_a_scratch_row_missing_from_canonical_is_reported(tmp_path: Path) -> None:
    """这是 pod H 的形状:搜索发生了,canonical 却一无所知。"""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "podX_arm1", "some_family", 45)

    found = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert [(c.family, c.exp_id, c.n_trials) for c in found] == [("some_family", "podX_arm1", 45)]


def test_a_row_already_in_canonical_is_not_reported(tmp_path: Path) -> None:
    """提升过的行不能再报——否则这道闸会一直红,而一直红等于没有闸。"""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    _write(pod, "podX_arm1", "some_family", 45)
    _write(canon, "podX_arm1", "some_family", 45)

    assert unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon)) == []


def test_the_canonical_ledger_never_reports_itself(tmp_path: Path) -> None:
    """canonical 不欠自己的账;把它当扫描源传进来必须是无操作,而不是把每一行都报一遍。"""
    canon = tmp_path / "canonical"
    _write(canon, "e2e_thing", "some_family", 3)

    assert unpromoted_charges([canon], canonical=LedgerRoot.scratch(canon)) == []


def test_a_directory_with_no_ledger_is_not_an_error(tmp_path: Path) -> None:
    """扫描根不存在或为空是常态(pod 还没跑过),不是失败。"""
    canon = tmp_path / "canonical"
    canon.mkdir()

    assert unpromoted_charges([tmp_path / "never_ran"], canonical=LedgerRoot.scratch(canon)) == []


def test_it_reports_every_missing_row_not_just_the_family(tmp_path: Path) -> None:
    """报到行级,因为 promote 是按 exp_id 幂等复制的——只报 family 无法告诉你还差哪几行。"""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    _write(pod, "arm_a", "fam", 10)
    _write(pod, "arm_b", "fam", 10)
    _write(canon, "arm_a", "fam", 10)

    found = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert [c.exp_id for c in found] == ["arm_b"]


def test_scanning_many_roots_aggregates_them(tmp_path: Path) -> None:
    canon = tmp_path / "canonical"
    canon.mkdir()
    _write(tmp_path / "podA", "a1", "fam_a", 1)
    _write(tmp_path / "podB", "b1", "fam_b", 2)

    found = unpromoted_charges(
        [tmp_path / "podA", tmp_path / "podB"], canonical=LedgerRoot.scratch(canon)
    )

    assert sorted(c.exp_id for c in found) == ["a1", "b1"]


def test_the_charge_it_reports_is_the_one_that_would_be_lost(tmp_path: Path) -> None:
    """n_trials 是这道闸存在的理由——报错里必须带上「漏了多少次搜索」,不然没人知道代价。"""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "sweep", "big_family", 386)

    (c,) = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert c.n_trials == 386
    assert "386" in str(c)


def test_a_real_run_into_a_scratch_ledger_is_detected(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """e2e:走完整的 run_experiment 路径,而不是手写一行 parquet。

    单元测试只证明「给我一行 parquet 我能比对」。真正要防的是 pod H 那种情形 —— 一次**真实的
    实验**把判决写进私有 ledger,然后没人 promote。所以这条测试从 harness 进,确认那次搜索
    确实以可检出的形态留在了 scratch 里。
    """
    import numpy as np

    from quant.experiment.harness import run_experiment

    canon, sandbox = tmp_path / "canonical", tmp_path / "sandbox"
    canon.mkdir()
    monkeypatch.setenv("QUANT_LEDGER", str(canon))

    idx = pd.date_range("2018-01-01", periods=900, freq="B", tz="UTC")
    rng = np.random.default_rng(11)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0004, 0.01, (len(idx), 2)), axis=0),
        index=idx,
        columns=["A", "B"],
    )

    run_experiment(
        lambda b: pd.DataFrame(0.5, index=b["close"].index, columns=b["close"].columns),
        bundle={"close": close},
        family="sandbox_only_family",
        lookback=20,
        holding=5,
        n_trials=7,
        ledger_root=LedgerRoot.scratch(sandbox),
        exp_id="sandbox_run",
        use_ledger_trials=False,
        financing_rate=0.0,
    )

    # the canonical history is unaware of it — which is exactly the silent hole
    from quant.experiment.ledger import family_history

    assert family_history(LedgerRoot.canonical(), "sandbox_only_family") == (0, None)

    # ...and that is now detectable rather than silent
    found = unpromoted_charges([sandbox], canonical=LedgerRoot.canonical())
    assert [(c.family, c.exp_id, c.n_trials) for c in found] == [
        ("sandbox_only_family", "sandbox_run", 7)
    ]


def test_promoting_clears_the_finding(tmp_path: Path) -> None:
    """检出 -> promote -> 不再检出。这条闭环缺了的话,这道闸会一直红。"""
    from quant.experiment.ledger import promote_scratch

    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "arm", "fam", 9)
    assert len(unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))) == 1

    promote_scratch(pod, dst=LedgerRoot.scratch(canon))

    assert unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon)) == []


# --- the CI gate: silence becomes a red build --------------------------------------------


def test_the_cli_gate_exits_nonzero_and_names_the_cost(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """一道只打印不退非零的闸等于没有闸——CI 不会因为 stdout 变红。"""
    from click.testing import CliRunner

    from quant.cli import cli

    canon, pod = tmp_path / "canonical", tmp_path / "pods" / "podZ" / "ledger"
    canon.mkdir()
    monkeypatch.setenv("QUANT_LEDGER", str(canon))
    _write(pod, "podZ_arm", "podZ_family", 45)

    res = CliRunner().invoke(
        cli, ["check-ledger-charges", "--root", str(pod), "--pods", str(tmp_path / "nopods")]
    )

    assert res.exit_code == 1, res.output
    assert "podZ_family" in res.output
    assert "45" in res.output  # the cost has to be visible, not just the fact


def test_the_cli_gate_is_green_when_everything_is_promoted(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli

    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    monkeypatch.setenv("QUANT_LEDGER", str(canon))
    _write(pod, "arm", "fam", 3)
    _write(canon, "arm", "fam", 3)

    res = CliRunner().invoke(
        cli, ["check-ledger-charges", "--root", str(pod), "--pods", str(tmp_path / "nopods")]
    )

    assert res.exit_code == 0, res.output
