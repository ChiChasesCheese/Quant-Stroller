"""一次瞬时 SSLEOFError 丢掉整轮 baseline 供给(qs-qvr1)。

票面记的是 2026-09-14 那次手动 dispatch:新 key 进了 secret、401 消失、provision 开始真实
取数,然后两次 attempt 都在拉到第 ~48 名时死于 ``ssl.SSLEOFError`` → urllib3
``MaxRetryError`` → ``requests.ConnectionError``,整个 job 红。票面把它拆成两条结构性问题,
本探针两条都钉。

**先说票面那两条断言测下来已经是绿的** —— 数字记在这里,免得下一个人重做(``AAA BBB CCC
DDD``、在 ``CCC`` 注入一次 ``ConnectionError(MaxRetryError(..., SSLEOFError))``):

* 「前 N-1 名的 csv 已落盘」——**已经成立**:第一次调用抛错后磁盘上有 ``['AAA','BBB']``。
  ``load_bars`` 是逐名写盘的,所以进度本来就不会整轮丢。
* 「第二次调用只拉第 N 名」——**已经成立**:call-2 的取数是 ``['CCC','DDD']``,
  一次都没有重拉 ``AAA``/``BBB``(cache-first 的 ``load_bars`` 把它们算成 envelope 命中)。

照票面原文写探针会立刻 XPASS —— 那就是 ADR-0012 要抓的「伪造缺陷」。所以本探针钉的是同一次
实测暴露出来的那条真缺陷:**没有重试**。

**主张一 · 瞬时错误不该让整轮作废。** ``ensure_remote_baseline`` 对 ``RequestException``
只做分类(auth → ``BaselineAuthError``,其余裸 ``raise``),不重试。于是一次**只要重发一次
就会成功**的 EOF 把后面所有名字一起带走:实测 ``DDD`` 从未被取过。90 名的篮子在一条会掐长
连接的出口上,这等于「永远收敛不了」——与 ``qs-lf4a`` 同根。
注意边界:**持续**失败必须继续裸抛。``tests/data/test_provision.py`` 里
``test_a_non_auth_failure_still_propagates_unconverted`` 把这条钉住了(离线的机器不许把整个
suite skip 掉),所以主张一只收窄到「一次性」那一种,阳性对照专门守这条边界。

**主张二 · job 红的时候缓存不保存。** ``.github/workflows/baseline.yml`` 用
``actions/cache@v4``(单步形态),它的 post 步骤在 job 失败时**不保存**。``restore-keys``
的前缀回落是好的,但它只能捞回「某次成功过的 run」——而这条 job 正是在失败,从来没有成功过,
于是每次 attempt 都从 0 名重新拉 90 名,再在第 ~48 名死一次。两条缺陷在这里相乘:没有重试
让它死,没有保存让它从头再死一次。票面给的修法是 ``actions/cache/restore`` +
``actions/cache/save`` 配 ``if: always()``。
"""

from __future__ import annotations

import ssl
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import requests
import yaml
from urllib3.exceptions import MaxRetryError

from quant.core.symbols import Symbol
from quant.data.provision import ensure_remote_baseline

#: 四个名字够了:一个在失败点之前(证明进度落盘)、失败点本身、一个在它之后(证明被带走)。
_UNIVERSE: list[dict[str, Any]] = [
    {"code": code, "start": "2024-01-01"} for code in ("AAA", "BBB", "CCC", "DDD")
]
_END = datetime(2024, 3, 1, tzinfo=UTC)
_FAIL_AT = "CCC"
_AFTER_FAIL = "DDD"

_WORKFLOW = Path(".github/workflows/baseline.yml")


class _FlakyOnce:
    """DataSource 形状的替身:在 ``_FAIL_AT`` 上抛 ``n_failures`` 次真实那条异常链,之后正常。

    零网络 —— 异常是构造出来的,不是发出去的。异常链刻意照票面复刻:
    ``ConnectionError`` 包 ``MaxRetryError`` 包 ``SSLEOFError``,因为被测代码按**类型**
    分类(``RequestException`` + ``response.status_code``),链的形状决定它走哪一支。
    """

    name = "flaky_remote"
    supported_markets = ("us.stock",)

    def __init__(self, n_failures: int) -> None:
        self.calls: list[str] = []
        self._remaining = n_failures

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        self.calls.append(symbol.code)
        if symbol.code == _FAIL_AT and self._remaining > 0:
            self._remaining -= 1
            raise requests.ConnectionError(
                MaxRetryError(
                    "HTTPSConnectionPool(host='eodhd.com', port=443)",
                    f"/api/eod/{symbol.code}.US?fmt=json",
                    ssl.SSLEOFError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred"),
                )
            )
        idx = pd.date_range(start, end, freq="B", tz="UTC")
        px = 100.0 + np.arange(len(idx), dtype=float)
        return pd.DataFrame(
            {"ts": idx, "open": px, "high": px + 1, "low": px - 1, "close": px, "volume": 1e6}
        )


def _landed(root: Path, code: str) -> bool:
    """这个名字的 bars 落盘了没有 —— 直接看 CsvBarStore 的布局,不碰异常。"""
    return (root / "us" / "stock" / code / "1d" / "bars.csv").is_file()


def _cache_steps() -> list[dict[str, Any]]:
    doc = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    for job in doc.get("jobs", {}).values():
        for step in job.get("steps", []) or []:
            if isinstance(step, dict) and str(step.get("uses", "")).startswith("actions/cache"):
                out.append(step)
    return out


def _saves_even_when_the_job_fails(step: dict[str, Any]) -> bool:
    """这一步会不会在 job 已经红了之后仍然保存。

    两种成立的形状:``actions/cache/save`` 配一个带 ``always()`` 的 ``if``,或者单步
    ``actions/cache`` 打开 ``save-always``。只认**无条件**的那种 —— 一个
    ``if: success()`` 的 save 步骤和没有 save 步骤是同一个结果。
    """
    uses = str(step.get("uses", ""))
    cond = str(step.get("if", ""))
    if uses.startswith("actions/cache/save"):
        return "always()" in cond
    return bool(step.get("save-always")) and not uses.startswith("actions/cache/restore")


@pytest.mark.xfail(
    strict=True,
    reason="qs-qvr1: ensure_remote_baseline 不重试传输层错误 —— 一次瞬时 SSLEOFError "
    "就把后面所有名字带走(实测 DDD 从未被取过)",
)
def test_one_transient_transport_error_does_not_lose_the_rest_of_the_universe(
    tmp_path: Path,
) -> None:
    src = _FlakyOnce(n_failures=1)

    ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=src)

    # 整个篮子都该在盘上 —— 包括失败点本身和它后面那个
    missing = [e["code"] for e in _UNIVERSE if not _landed(tmp_path, str(e["code"]))]
    assert not missing, f"一次瞬时 EOF 之后这些名字没有落盘:{missing}"
    assert _FAIL_AT in src.calls[1:], "失败的那个名字从来没有被重发过"


@pytest.mark.xfail(
    strict=True,
    reason="qs-qvr1: baseline.yml 用单步 actions/cache@v4,job 红时 post 步骤不保存 "
    "⇒ 下一次 attempt 又从 0 名拉起",
)
def test_the_baseline_workflow_keeps_the_cache_it_already_paid_for() -> None:
    steps = _cache_steps()
    assert steps, f"{_WORKFLOW} 里一个 actions/cache 步骤都没有 —— 这条探针该改了"
    assert any(_saves_even_when_the_job_fails(s) for s in steps), (
        "没有任何一步会在 job 失败后保存 .baseline_cache:"
        f"{[(s.get('uses'), s.get('if')) for s in steps]}"
    )


def test_the_injected_eof_really_aborts_the_run_positive_control(tmp_path: Path) -> None:
    """注入真的会响,而且**持续**失败必须继续裸抛。

    一条探针最容易坏的方式是替身其实没抛 —— 那样主张一会因为「什么都没发生」而变绿。这里
    把失败调成持续的:``ensure_remote_baseline`` 必须抛 ``ConnectionError``、必须**不是**
    ``BaselineAuthError``(传输层错误没有 status,不许被当成换 key 就能解决的问题),而且
    失败点之后的名字一个都不许落盘。

    同时这也是主张一的边界守卫:修主张一的人如果用「吞掉传输层错误」来换绿,这条对照会红 ——
    ``tests/data/test_provision.py::test_a_non_auth_failure_still_propagates_unconverted``
    钉的是同一条线(离线的机器不许把 suite skip 掉)。
    """
    from quant.data.provision import BaselineAuthError

    src = _FlakyOnce(n_failures=99)

    with pytest.raises(requests.ConnectionError) as excinfo:
        ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=src)

    assert not isinstance(excinfo.value, BaselineAuthError)
    assert _FAIL_AT in src.calls, "替身根本没被问到失败的那个名字 —— 注入没生效"
    assert not _landed(tmp_path, _AFTER_FAIL), "失败点之后的名字竟然落盘了 —— 注入没拦住循环"
    # 票面那条「进度不会整轮丢」的断言:实测已经成立,顺手钉成回归守卫
    assert _landed(tmp_path, "AAA") and _landed(tmp_path, "BBB")


def test_the_workflow_cache_detector_really_fires_positive_control() -> None:
    """判据不是「文件里出现 always()」,而是**这一步**无条件保存。

    给它三个已知答案:一个带 ``always()`` 的 save 步骤该判成立;同一个 save 步骤换成
    ``if: success()`` 该判不成立(否则这条闸会被一个看起来很像的 if 骗过去);而
    ``actions/cache/restore`` 即使打开 ``save-always`` 也不算 —— restore 不保存。
    """
    assert _saves_even_when_the_job_fails({"uses": "actions/cache/save@v4", "if": "always()"})
    assert not _saves_even_when_the_job_fails({"uses": "actions/cache/save@v4", "if": "success()"})
    assert not _saves_even_when_the_job_fails(
        {"uses": "actions/cache/restore@v4", "save-always": True}
    )
    # 真实的那一步必须被看见(否则主张二是在对空集求 any)
    assert _cache_steps(), "解析 baseline.yml 没拿到任何 cache 步骤"
