"""qs-e1nu.23: 记分板把「没申报 arm」读成了「候选策略臂」——最宽松的那个方向。

`scoreboard()` 里只有一行:``df["arm"] = df["arm"].fillna("strategy")``。它把 pre-arm 时代
的历史行**静默追认**成候选策略臂,于是两类绝不该当成家族成果的行冒名上榜:

* ``top_overlay_rig``:qs-hbo7 的诚实重跑把四条 naive 基线申报为 ``arm="control"``
  (``n_trials_effective`` 30-45),但 ``_derisk_0.5`` / ``_derisk_1`` 两行是重跑**够不到**的
  陈旧行(``arm`` 空、``n_trials_effective`` 5/10、``benchmark_sharpe`` 还是旧的 0.709566)。
  ``research/top_overlay_e2e.py`` 的 docstring 自己写着那两个 exp_id 是 look-ahead oracle
  ——「an upper bound proving the rig, never a result」,而且「cannot self-heal — nothing
  honest may carry those names」。今天它们是整个 overlay 段的第一名:PASS 1.010 / 0.886。
* ``top_cn_issuance``:六行 ``arm`` **全空**(零申报)。它仅有的两个 PASS 是
  ``_base_voltarget`` 0.447 和 ``_guard_nearhigh`` 0.494 —— 姊妹 family 里**完全相同的
  exp_id 后缀**被显式申报为 ``arm="control"``(``top_issuance_supply_guard_nearhigh`` 等),
  也就是说榜首是它自己的对照臂。

第三条是读侧的:``load_ledger`` 用一次 duckdb glob 读整个目录,ADR-0004 的无锁并行写下
三个脚本同时写主账时会撞出 ``TProtocolException``(事后串行重读干净、无文件损坏)。**竞态
靠重试消解,对所有调用方一视同仁;而「文件持久读不动」时的降级是调用点显式 opt-in 的
(``tolerate_unreadable=True``)—— 只有展示面用它。** 计费路径(``family_history`` →
``finish_experiment``)照旧抛:降级读会把一次响亮的崩溃换成静默少计 N,而那个被缩小的 N
会永久写进 append-only 日志。

**关于本文件的 fixture,如实说明**:``record()`` 的临时文件是 ``.{exp_id}.{pid}.tmp``、
``promote_scratch`` 是 ``.{stem}.{pid}.promote.tmp``,**都不匹配 ``*.parquet``**,所以生产
里那个 TProtocolException 不是读到了半写的 ``.parquet``,而是 duckdb 对 churn 中的目录做
listing/metadata 的竞态。这里用「目录里混一个截断 parquet」构造,覆盖的是**同一条容错
路径**(读不动的文件不许把整段历史读瞎),不声称它复现了那个 TProtocolException。

ADR-0004 的铁律:**动投影不动日志**。append-only 事件日志一行不改,主账里那两行 oracle 的
物理去留是 owner 决策;投影只负责不呈现。

四条主张立票时全红(`xfail(strict=True)` 吸收),本票的修复里转绿,标记随之摘除 —— 红的
那一版在提交历史里(见本文件的第一个 commit),它们从此是永久的回归守卫。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from quant.experiment.ledger import (
    ARM_UNDECLARED,
    LedgerReadDegraded,
    family_history,
    load_ledger,
    scoreboard,
)

_SNAPSHOT = Path(__file__).resolve().parents[2] / "research" / "ledger_snapshot.parquet"


def _row(
    family: str,
    exp_id: str,
    sharpe: float,
    *,
    arm: str | None,
    verdict: str = "REJECT",
    stack: str = "overlay",
    n_trials: int = 5,
    n_trials_effective: float | None = None,
) -> dict[str, Any]:
    return {
        "exp_id": exp_id,
        "family": family,
        "arm": arm,
        "verdict": verdict,
        "sharpe": sharpe,
        "stack": stack,
        "market": "us.stock",
        "n_trials": n_trials,
        "n_trials_effective": n_trials if n_trials_effective is None else n_trials_effective,
        "n_trials_effective_scope": "local",
        "benchmark_sharpe": 0.7,
        "ts_n_obs": 5000,
        "dsr_prob": 0.99,
    }


def _rig_ledger() -> pd.DataFrame:
    """``top_overlay_rig`` 的形状:四条**已申报**的对照臂 + 两行 arm 空的陈旧 oracle。"""
    return pd.DataFrame(
        [
            _row("rig", "rig_naked_control", 0.610494, arm="control", n_trials_effective=30),
            _row("rig", "rig_base_ddguard", 0.588339, arm="control", n_trials_effective=40),
            _row("rig", "rig_base_voltarget", 0.516583, arm="control", n_trials_effective=45),
            _row("rig", "rig_base_ma200", 0.490784, arm="control", n_trials_effective=35),
            # 重跑够不到的两行:arm 空,分数最高,今天冒名榜首
            _row("rig", "rig_derisk_1", 1.010494, arm=None, verdict="PASS", n_trials_effective=10),
            _row("rig", "rig_derisk_0.5", 0.885881, arm=None, verdict="PASS", n_trials_effective=5),
        ]
    )


# --------------------------------------------------------------------------------------
# 主张 1:family 已经会申报 arm 了,那条始终没申报的行就不是候选(top_overlay_rig)
# --------------------------------------------------------------------------------------


def test_an_undeclared_row_does_not_outrank_a_familys_declared_arms() -> None:
    sb = scoreboard(_rig_ledger())
    assert list(sb["family"]) == ["rig"]  # family 不许从榜上消失
    row = sb.iloc[0]
    assert row["verdict"] != "PASS", "没申报是候选臂的行,不许把它的 PASS 当成家族判决"
    assert not (pd.notna(row["sharpe"]) and float(row["sharpe"]) == pytest.approx(1.010494)), (
        "1.010 是 arm 空的陈旧 oracle 行,不许当成 family 的成绩"
    )


def test_the_committed_snapshot_shows_no_undeclared_overlay_pass() -> None:
    """真快照上的验收点:overlay 判决天生是比较性的,没说清站哪侧就撑不起一个 PASS。"""
    sb = scoreboard(load_ledger(_SNAPSHOT))
    assert "arm" in sb.columns, "记分板必须让读者看得见榜首那一行是不是申报过的候选"
    undeclared = sb[sb["arm"] == ARM_UNDECLARED]
    # 先证明筛子咬得到东西:真快照上确实存在未申报的榜首行,否则下面那条会空过。
    assert not undeclared.empty, "快照上一行未申报的榜首都没有 —— 这条断言会变成空过"
    fake = undeclared[(undeclared["stack"] == "overlay") & (undeclared["verdict"] == "PASS")]
    assert fake.empty, f"未申报 arm 的 overlay 行仍在以 PASS 上榜:{list(fake['family'])}"


def test_top_cn_issuance_fake_pass_is_gone() -> None:
    """票面点名的那一行:``_guard_nearhigh`` 0.494 —— 姊妹 family 里同后缀是 control。"""
    sb = scoreboard(load_ledger(_SNAPSHOT)).set_index("family")
    assert "top_cn_issuance" in sb.index, "family 本身必须留在榜上(诚实 N 不许缩水)"
    assert sb.loc["top_cn_issuance", "verdict"] != "PASS"


# --------------------------------------------------------------------------------------
# 主张 2:load_ledger 撞上并行写不许把整段历史读瞎
# --------------------------------------------------------------------------------------


def _seed(root: Path, n: int = 2) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        pd.DataFrame([_row("fam", f"e{i}", 0.1 * i, arm="strategy")]).to_parquet(
            root / f"e{i}.parquet", index=False
        )
    return root


def test_load_ledger_survives_a_half_written_parquet(tmp_path: Path) -> None:
    root = _seed(tmp_path / "led")
    good = (root / "e0.parquet").read_bytes()
    (root / "half.parquet").write_bytes(good[: len(good) // 2])  # 半写/截断
    # 跳过绝不许是静默的:少读一行 = 少收一次 trial 费,而少收是唯一不许悄悄发生的方向。
    with pytest.warns(LedgerReadDegraded, match="UNDER-charge") as caught:
        df = load_ledger(root, tolerate_unreadable=True)
    assert sorted(df["exp_id"]) == ["e0", "e1"], "完整的行必须照常读出来"
    assert "half.parquet" in str(caught[0].message), "警告必须点名是哪个文件掉了"
    # 而计费侧根本不许走到这里:容忍是调用点自己声明的,默认照旧抛(见 test_ledger_root)。
    with pytest.raises(duckdb.Error):
        load_ledger(root)


# --------------------------------------------------------------------------------------
# 阳性对照:检测逻辑真的会响 / 修复不许波及正常路径
# --------------------------------------------------------------------------------------


def test_a_declared_strategy_arm_still_ranks_normally_positive_control() -> None:
    """正常申报的行照常排名——修复只针对「未申报」,不许连坐申报过的家族。"""
    led = pd.DataFrame(
        [
            _row("mvt", "mvt_raw", 0.900, arm="control"),
            _row("mvt", "mvt_vt", 0.879, arm="strategy", verdict="PASS"),
        ]
    )
    row = scoreboard(led).iloc[0]
    assert float(row["sharpe"]) == pytest.approx(0.879)
    assert row["verdict"] == "PASS"
    assert float(row["control_sharpe"]) == pytest.approx(0.900)
    assert bool(row["beats_control"]) is False


def test_a_pre_arm_alpha_family_is_still_a_candidate_positive_control() -> None:
    """整段 pre-arm 历史(143 族里 122 族)不许被这次收紧掏空:没有任何申报、
    且判决不是比较性的(alpha vs 零),未申报仍按候选读。"""
    led = pd.DataFrame([_row("some_alpha", "legacy", 0.7, arm=None, verdict="PASS", stack="alpha")])
    row = scoreboard(led).iloc[0]
    assert float(row["sharpe"]) == pytest.approx(0.7)
    assert row["verdict"] == "PASS"


def test_the_honest_n_is_untouched_by_the_demotion_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**绝不放宽**:降级只发生在投影侧,累计计费一分不许少收(ADR-0004 动投影不动日志)。"""
    # family_history 对 scratch root 会再读 canonical(never-lenient),这里指到空目录保持封闭
    monkeypatch.setenv("QUANT_LEDGER", str(tmp_path / "empty_canonical"))
    root = tmp_path / "led"
    root.mkdir()
    for r in _rig_ledger().to_dict("records"):
        pd.DataFrame([r]).to_parquet(root / f"{r['exp_id']}.parquet", index=False)
    prior, _ = family_history(root, "rig")
    assert prior == 45, "45 = 各 lineage 的 max n_trials_effective;降级不许让它变小"
    sb = scoreboard(load_ledger(root))
    assert int(sb.iloc[0]["cum_trials"]) == 45
    assert int(sb.iloc[0]["n_runs"]) == 6, "六次搜索都发生过,一次都不许从账上消失"


def test_the_truncated_fixture_really_is_unreadable_positive_control(tmp_path: Path) -> None:
    """探针的 fixture 必须真的咬人:截断文件单独读就该抛 duckdb 错。"""
    root = _seed(tmp_path / "led", n=1)
    good = (root / "e0.parquet").read_bytes()
    bad = root / "half.parquet"
    bad.write_bytes(good[: len(good) // 2])
    with pytest.raises(duckdb.Error):
        duckdb.sql(f"SELECT * FROM read_parquet('{bad}', union_by_name=true)").df()


def test_a_complete_ledger_dir_loads_every_row_positive_control(tmp_path: Path) -> None:
    """容错不许变成「悄悄少读」:目录干净时一行都不能丢。"""
    root = _seed(tmp_path / "led", n=4)
    assert sorted(load_ledger(root)["exp_id"]) == ["e0", "e1", "e2", "e3"]
