"""`short_rate_series` 的宏观仓根曾是**相对路径**,于是判决数字跟着 cwd 走(qs-e1nu.31)。

**已修复 —— 本文件从主张变成回归守卫**(strict xfail 已摘,见文末「修法」)。

`quant.data.macro.rates.short_rate_series` 建的曾是 `MacroStore(root="market_data/macro")` ——
相对路径,按 **cwd** 解析;`MacroStore.__init__` 还会把它 **mkdir** 出来,随后 `load_macro`
发现仓是空的,就**从网络取**。它服务的调用方是 `run_experiment`(`harness.py:640`),也就是
**每一条 Sharpe 都被这个 cwd 决定**。

qs-e1nu.14(#660)用真 vendor 实测过一次:从 `/tmp` 跑创建了 `/tmp/market_data/macro/UST3M.csv`
(114KB),融资费均值从 **0.005739** 变成 **0.000555**,每个 Sharpe 跟着动。那个 0.005739 量的是
一条 2010-2019 的 **B-day 日历索引**(2607 天,也就是下面的 `IDX`);GOLDEN 的
`financing/mean_rate_over_panel` 走的是 golden 面板**自己的 2516 个交易日**,值是 **0.005734**。
同一条 UST3M、两条索引,别混着说。

最阴的是第三条:`short_rate_series` 在联网重取的情况下**仍然返回 `source="ust3m"`** ——
这个标签标的是「哪条**序列**应答了」,不是「从哪个**仓**读的」,所以 `assert source == "ust3m"`
这类守卫在重取时照样通过,#660 只能靠「数字动了而标签没动」反推。

(标签到不了 ledger 是另一回事:`harness.py:640` 直接 `_rate, _ = short_rate_series(...)` 把它
丢了,`financing_source` 记的一律是 `"explicit"` —— 立了 qs-e1nu.33,不在本票范围。)

**探针不联网**:vendor 缝(`ingest.default_macro_source`)被换成一个计数桩,返回一条刻意不同的
UST3M(平 4.25%)。桩被调用 = 「本来会走网络」。另有一道 socket 守卫(见 `_no_network`),
把「零联网」从承诺变成可观测的事实。本文件实测(未修复态,`git show dbb3a9cb` 那一版):
    从仓根   mean_rate=0.005739  source='ust3m'  vendor_calls=0
    从临时 cwd mean_rate=0.042500  source='ust3m'  vendor_calls=1  且建出了 market_data/macro/
标签两边都是 'ust3m',所以 `assert source == "ust3m"` 这类守卫在重取时照样绿。

**修法**(三处,都在被测层而不是调用方):`MacroStore` 把相对 root 锚到 `PROJECT_ROOT`、
并把 mkdir 推迟到写路径;`load_macro`/`macro_panel` 增 `offline=`(不建 source、不取、不记
envelope);`short_rate_series` 默认走 offline,只有显式 `allow_network=True` 且 store 的
fetch envelope 真被撑开时,标签才变成 `ust3m:network`。

注意第二臂为什么必须自己造一个空仓:committed 仓记的 fetch envelope 是 1970-01-01..2037-02-27,
仓里任何调用方建得出的索引都落在里面 ⇒ `_gaps` 恒空 ⇒ 即便传 `allow_network=True` 也**不会真取**,
标签仍是 `ust3m`。所以 `ust3m:network` 这条路径在生产上到不了,只有 envelope 盖不住窗口的仓
(实践中就是手工造的空仓)才走得到。
"""

from __future__ import annotations

import os
import socket
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

import quant.data.macro.ingest as ingest
from quant.data.macro.base import MACRO_COLS
from quant.data.macro.rates import short_rate_series
from quant.data.macro.store import MacroStore

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型
    from collections.abc import Iterator

#: 判决窗口:baseline golden 面板自己的索引(2010-2019 工作日)。
IDX = pd.date_range("2010-01-04", "2019-12-31", freq="B", tz="UTC")

#: 委托给 committed `market_data/macro/UST3M.csv` 时,**`IDX` 这条 B-day 日历索引上**(2607 天)
#: 的均值。这**不是** #660 GOLDEN 钉的那个数 —— 那条钉走 golden 面板自己的索引(2516 个交易日),
#: 值为 0.005734(`tests/integration/test_baseline_golden.py:147`,自 `cdb2633a` 起未变)。
#: 同一条 UST3M 序列、两条不同索引,相差 5.4e-06:混着说会让「数字没动」指向错的对象。
COMMITTED_MEAN_RATE = 0.005739

#: 桩 vendor 返回的平坦曲线(percent)。刻意既不等于真序列均值,也不等于
#: `DEFAULT_ANNUAL_RATE`(4%)—— 否则「数字没动」可能只是两条都退化成了 fallback。
_STUB_PERCENT = 4.25

REPO_ROOT = Path(__file__).resolve().parents[2]


class _NetworkReachedError(RuntimeError):
    """探针里任何一次真出网都必须炸,而不是安静地慢一下。"""


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """把「零联网」变成可观测的:任何一次真 connect 立刻 `_NetworkReachedError`。

    vendor 桩挡的是**这个仓知道的**出网点;这道守卫挡的是所有其它的。两者分工刻意不同 ——
    桩告诉我们「本来会取网」,守卫保证「实际没取网」。
    """

    def _boom(*args: object, **kwargs: object) -> None:
        raise _NetworkReachedError(f"探针试图真出网:{args!r}")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)


class _CountingStubVendor:
    """站在 vendor 缝上的计数桩:被调用一次 = 未修复态下的一次真 fetch。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        self.calls.append(tuple(series_ids))
        dates = pd.date_range(start, end, freq="D", tz="UTC")
        return pd.DataFrame({"series_id": series_ids[0], "date": dates, "value": _STUB_PERCENT})[
            MACRO_COLS
        ]


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> _CountingStubVendor:
    stub = _CountingStubVendor()
    monkeypatch.setattr(ingest, "default_macro_source", lambda: stub)
    return stub


@contextmanager
def _cwd(path: Path) -> Iterator[None]:
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


@dataclass(frozen=True)
class _Run:
    mean: float
    source: str
    vendor_calls: int
    polluted: bool


def _resolve_from(cwd: Path, vendor: _CountingStubVendor) -> _Run:
    """从 `cwd` 解析一次短端利率,记下四个可观测量。"""
    before = len(vendor.calls)
    with _cwd(cwd):
        rate, source = short_rate_series(IDX)
    return _Run(
        mean=float(rate.mean()),
        source=source,
        vendor_calls=len(vendor.calls) - before,
        polluted=(cwd / "market_data" / "macro").is_dir(),
    )


# --------------------------------------------------------------------------------------
# 主张
# --------------------------------------------------------------------------------------


def test_a_foreign_cwd_does_not_reach_for_a_vendor(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """(a) 零联网:判决路径上的短端利率不许因为 cwd 变了就去问 vendor。"""
    assert _resolve_from(tmp_path, vendor).vendor_calls == 0


def test_a_foreign_cwd_is_not_polluted(vendor: _CountingStubVendor, tmp_path: Path) -> None:
    """(b) 不拉屎:从别人的目录跑批,不该在别人的目录里长出一棵 market_data/。"""
    run = _resolve_from(tmp_path, vendor)
    assert not (tmp_path / "market_data").exists(), (
        f"{tmp_path}/market_data 被创建了(store dir={run.polluted})"
    )


def test_the_resolved_rate_is_cwd_independent(vendor: _CountingStubVendor, tmp_path: Path) -> None:
    """(c) 数字不动:同一个 index,从哪儿跑都必须解析出 committed 序列的那条费率。"""
    foreign = _resolve_from(tmp_path, vendor)
    assert round(foreign.mean, 6) == COMMITTED_MEAN_RATE


def test_the_label_cannot_stay_silent_while_the_number_moves(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """守卫诚实性:数字动了而标签不动,是让 `assert source == "ust3m"` 变哑的那个性质。

    这条比上一条弱、也更耐改:任何一种修法都必须让「重取」在**标签或数字**上留下痕迹。
    """
    repo = _resolve_from(REPO_ROOT, vendor)
    foreign = _resolve_from(tmp_path, vendor)
    assert foreign.mean == repo.mean or foreign.source != repo.source, (
        f"数字从 {repo.mean} 漂到 {foreign.mean},而标签两边都是 {repo.source!r}"
    )


def test_the_source_label_distinguishes_cache_from_network(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """验收判据第二条:`source` 必须能把「缓存命中」和「网络取回」分开。

    两臂对照 —— committed 仓(必然缓存命中)对一个空仓 + 显式允许联网(必然 vendor 应答)。
    """
    cached_rate, cached_source = short_rate_series(IDX)
    fetched_rate, fetched_source = short_rate_series(
        IDX, store=MacroStore(root=tmp_path / "scratch"), allow_network=True
    )

    assert len(vendor.calls) == 1, "只有第二臂该问 vendor"
    assert cached_source != fetched_source
    assert cached_source == "ust3m"
    assert round(float(cached_rate.mean()), 6) == COMMITTED_MEAN_RATE
    assert round(float(fetched_rate.mean()), 6) == round(_STUB_PERCENT / 100.0, 6)


def test_run_experiment_is_cwd_invariant_and_offline(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """验收判据第一条,端到端:从任意 cwd 跑 `run_experiment`,数字不变且零联网。

    合成面板(不依赖 baseline cache,所以这条不会退化成 skip)。真数据上的同一件事由
    `tests/integration/test_baseline_golden.py` 的 verdict 钉负责。
    """
    from quant.experiment.harness import run_experiment

    rng = np.random.default_rng(0)
    idx = pd.date_range("2015-01-01", periods=760, freq="B", tz="UTC")
    codes = [f"S{i}" for i in range(6)]
    close = pd.DataFrame(
        100.0 * (1.0 + rng.normal(0.0004, 0.011, size=(len(idx), len(codes)))).cumprod(axis=0),
        index=idx,
        columns=codes,
    )

    def _signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return bundle["close"].pct_change(20)

    def _run(cwd: Path, ledger_root: Path) -> tuple[object, ...]:
        with _cwd(cwd):
            res = run_experiment(
                _signal,
                {"close": close},
                family="qs_e1nu_31_cwd_invariance",
                lookback=20,
                holding=5,
                n_trials=1,
                ledger_root=ledger_root,
                fee_bps=10.0,
                exp_id="qs_e1nu_31_cwd_invariance",
                use_ledger_trials=False,
            )
        return (
            res.verdict,
            round(res.sharpe, 10),
            round(float(res.detail["financing"]["rate"]), 10),
        )

    from_repo = _run(REPO_ROOT, tmp_path / "ledger_a")
    from_foreign = _run(tmp_path, tmp_path / "ledger_b")

    assert from_repo == from_foreign
    assert vendor.calls == []
    assert not (tmp_path / "market_data").exists()


# --------------------------------------------------------------------------------------
# 阳性对照 —— 上面每一条「没发生」的断言,都要先证明它**有能力**看见「发生了」
# --------------------------------------------------------------------------------------


def test_the_vendor_counter_counts_a_real_fetch_positive_control(
    vendor: _CountingStubVendor, tmp_path: Path
) -> None:
    """对照 (a):计数器不是死的 —— 对一个空仓走正常 `load_macro`,它确实 +1。"""
    store = MacroStore(root=tmp_path / "empty_store")
    df = ingest.load_macro(["UST3M"], datetime(2015, 1, 1), datetime(2015, 6, 30), store=store)

    assert len(vendor.calls) == 1
    assert not df.empty


def test_the_pollution_detector_sees_a_real_store_positive_control(tmp_path: Path) -> None:
    """对照 (b):检测器盯的是对的路径 —— 真在那儿建一个仓,它必须看得见。"""
    assert not (tmp_path / "market_data").exists()

    MacroStore(root=tmp_path / "market_data" / "macro").write(
        pd.DataFrame(
            {
                "series_id": ["UST3M"],
                "date": [pd.Timestamp("2015-01-02", tz="UTC")],
                "value": [0.02],
            }
        )[MACRO_COLS]
    )

    assert (tmp_path / "market_data" / "macro").is_dir()


def test_the_committed_store_answers_offline_positive_control(
    vendor: _CountingStubVendor,
) -> None:
    """对照 (c):从仓根跑**本来就**是零联网的缓存命中,且在 `IDX` 上给出 0.005739。

    没有这一条,「两臂数字相等」也可能是因为两臂都退化成了 4% 的 fallback ——
    那样探针量的就是别的东西(qs-ge8a 的教训)。
    """
    run = _resolve_from(REPO_ROOT, vendor)

    assert run.vendor_calls == 0
    assert run.source == "ust3m"
    assert round(run.mean, 6) == COMMITTED_MEAN_RATE
    assert round(run.mean, 6) != round(_STUB_PERCENT / 100.0, 6)


def test_the_network_guard_actually_fires_positive_control() -> None:
    """对照:`_no_network` 不是装饰品 —— 真去 connect 一定炸。

    没有这一条,「零联网」只是一句承诺:一道从不响的守卫和没有守卫长得一模一样。
    """
    with pytest.raises(_NetworkReachedError):
        socket.create_connection(("example.invalid", 80))

    with pytest.raises(_NetworkReachedError):
        socket.socket().connect(("example.invalid", 80))
