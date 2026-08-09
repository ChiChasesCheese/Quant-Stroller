"""replay 金样文件的 provision fallback:401 已经不再 ERROR,但它兜得太宽(qs-e1nu.19)。

**文件名**:闸的映射 `quant.probes.probe_path` 只把 `-` 换成 `_`,点号原样保留 ——
`qs-e1nu.19` 会映射到 `tests/probes/test_qs_e1nu.19.py`,而 pytest **收集不了**它
(实测 `ModuleNotFoundError: No module named 'test_qs_e1nu'`,模块名不能带点)。本票是
`task` 不是 `bug`,闸只门 bug(`test_only_bugs_are_gated`),所以这里用可收集的
`test_qs_e1nu_19.py`。**留给上游的一条**:哪天真出现一张带点号 id 的 *bug* 票,那道闸会
要求一个装不进 pytest 的文件名 —— 那是 `probe_path` 自己的缺陷,不在本票范围内。

## 原始主张:被证伪

票面主张是「`tests/experiment/test_replay_decisions_golden.py` 的 docstring 说无法 provision
时 SKIP,但对 EODHD 401 实际 ERROR」。**本机实测(.env 里是 qs-08h7 那把死 key)现在是
2 skipped / 0 error** —— 主张在当前 main 上不成立。

机制是可查的,而且是**继承带来的**:W2/W3 观察到 ERROR 时,401 从 provision 逃出来的形态是
`requests.HTTPError`,它继承 `OSError`,**不是** `RuntimeError`,于是穿过了本文件的
`except RuntimeError` 落进 fixture 外面 —— 模块级 autouse fixture 里逃出来的非
`Skipped` 异常就是 ERROR。#637(qs-wm55)把 401/403 改成抛
`BaselineAuthError`,而它**恰好**继承 `RuntimeError` —— 于是本文件那条它从没提过的兜底
顺手接住了它。#637 的 diff 一行都没碰本文件(`git show f4046015 --stat`)。

## 还活着的缺陷:兜底比它该管的宽

`except RuntimeError` 无法区分两件必须区别对待的事:

* 「环境供给不上」(没 key / key 被拒)—— 该 skip;
* 「数据或代码坏了」—— 必须**响亮地炸**。

而 `RuntimeError` 两边都盖:`RawUnavailableError` 就是仓内一个现成的非 auth
`RuntimeError`(`quant.data.sources.raw_src`)。`provision.py` 里 `BaselineAuthError`
的 docstring 已经把这条界线写死了 ——「一个『什么都算』的异常会让损坏的基线被静悄悄地
skip 掉,那比它替换掉的 ERROR 更坏」—— 本文件正是那个「什么都算」的调用点:它拿到了一个
专门为分流而造的**类型**,却一次都没读。

两条主张(立票时红,本票的修复里已转绿,`xfail(strict=True)` 随之摘除 —— 红的那一版在
提交历史里;它们从此是永久的回归守卫):

1. 非 auth 的 provisioning 失败必须继续抛,不许被吞成 skip;
2. key 被拒时的 skip 原因要指向 qs-08h7(轮换 key 的那张票),与 `tests/conftest.py`
   的闸同一套话术 —— 本文件 docstring 自称「same convention as the ``baseline_data``
   marker」,而立票时的消息里没有这条线索。

探针零网络:在 `requests.get` 的缝上塞 401 应答,让**真的** provision 路径整条跑一遍
(真 `EODHDEODSource` → 真 `load_bars` → 真 `ensure_remote_baseline`),再把金样文件
**自己那个 fixture 的函数体**拿来跑,问它放什么出来。用的 key 是探针自造的假串。
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlencode

import pytest
import requests

from quant.config import settings
from quant.data.provision import BaselineAuthError
from quant.data.sources.raw_src import RawUnavailableError
from tests.experiment import test_replay_decisions_golden as golden

#: 探针自己造的凭据串 —— 真 key 不出现在本文件任何地方。
_PROBE_KEY = "probe-key-e1nu19-not-a-real-credential"


@pytest.fixture(autouse=True)
def _leave_no_settings_behind() -> Iterator[None]:
    """`settings()` 是 lru_cache 的:setenv 之后清、**跑完再清一次**,不给后面的测试
    留一个「读到什么取决于执行顺序」的哑雷(仓规,qs-wm55 复审 F6 同款)。"""
    yield
    settings.cache_clear()


def _fixture_body() -> Callable[[], None]:
    """金样文件那个 module-scoped autouse fixture 的**函数体**。

    pytest 9 把 fixture 包成 `FixtureFunctionDefinition`(直接调会报错),8.x 是带标记的
    原函数。两种形态都认,拿不到就原样返回 —— 版本细节不该让一条主张变成假绿。
    """
    fixture: Any = golden._ensure_baseline_cache
    getter = getattr(fixture, "_get_wrapped_function", None)
    if callable(getter):
        return cast(Callable[[], None], getter())
    return cast(Callable[[], None], getattr(fixture, "__wrapped__", fixture))


def _fake_401(url: str, params: dict[str, Any]) -> requests.Response:
    """一个真实形状的 401 应答:`raise_for_status()` 的消息由 status/reason/url 拼出。"""
    resp = requests.Response()
    resp.status_code = 401
    resp.reason = "Unauthorized"
    resp.url = f"{url}?{urlencode(params)}"
    return resp


def _cold_cache_with_a_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """key 在、缓存空 —— 于是 fixture 必然走到 provision 那一步。

    缓存必须指向空 tmp:`load_bars` 是 cache-first,开发机上已填充的 `.baseline_cache`
    会让 `_baseline_cache_ready()` 直接返回 True,探针就在量别的东西了(qs-ge8a 的教训)。
    """
    monkeypatch.setenv("EODHD_API_KEY", _PROBE_KEY)
    monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "empty_cache"))
    settings.cache_clear()


def _wire_401(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """本票描述的那台机器:.env 里躺着一把已经被 vendor 拒掉的 key。"""
    _cold_cache_with_a_key(monkeypatch, tmp_path)

    def _no_network(url: str, **kwargs: Any) -> requests.Response:
        return _fake_401(url, dict(kwargs.get("params") or {}))

    monkeypatch.setattr(requests, "get", _no_network)


# --------------------------------------------------------------------------------------
# 主张(本票的修复里已转绿,xfail 随之摘除 —— 红的那一版在提交历史里,从此是回归守卫)
# --------------------------------------------------------------------------------------


def test_a_non_auth_provisioning_failure_still_fails_loudly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """主张一:只有「供给不上」才该 skip;坏掉的数据/代码必须继续炸。

    注入 `RawUnavailableError` —— 仓内一个现成的**非 auth** `RuntimeError`。重要的是它的
    **形状**(一个不是凭据问题、却仍是 `RuntimeError` 的失败从 provision 里逃出来),
    而裸的 `except RuntimeError` 认不出这个区别:它把一次真故障翻译成一行绿色的 skip,
    于是金样比对被静悄悄地跳过,而它正是这个文件存在的全部理由。
    """
    _cold_cache_with_a_key(monkeypatch, tmp_path)

    def _boom(*_a: Any, **_kw: Any) -> Path:
        raise RawUnavailableError("raw bars unavailable off-fornax")

    monkeypatch.setattr("quant.data.provision.ensure_remote_baseline", _boom)

    # `Skipped` 继承 `BaseException`,`pytest.raises` 不会拦它 —— 放任它逃出去,**这条探针
    # 自己**就被记成 skipped,而 xfail 不把 skip 当红。一条会自己变成 skip 的探针是一条哑
    # 探针(qs-ge8a 的失败模式换了身衣服),所以在这里就地把它翻译成一次失败。
    try:
        with pytest.raises(RawUnavailableError):
            _fixture_body()()
    except pytest.skip.Exception as exc:
        pytest.fail(f"非 auth 的 provisioning 失败被吞成了 skip,金样比对被静悄悄跳过:{exc}")


def test_a_rejected_key_points_the_reader_at_the_rotation_ticket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """主张二:被拒的 key 要在 skip 里留下下一步。

    本文件 docstring 自称与 `tests/conftest.py` 的 `baseline_data` 闸「same convention」,
    而那道闸给的是 `EODHD key rejected/unentitled (401) — see qs-08h7`。今天这里给的是
    一句「unprovisionable」加一段异常原文 —— 一个读者看到它没有任何线索该做什么。
    401 与 403 在这家 vendor 也不是同一个诊断(403 = 套餐没覆盖,key 本身好的)。
    """
    _wire_401(monkeypatch, tmp_path)

    with pytest.raises(pytest.skip.Exception) as excinfo:
        _fixture_body()()

    assert "qs-08h7" in str(excinfo.value)
    assert "rejected/unentitled" in str(excinfo.value)


# --------------------------------------------------------------------------------------
# 阳性对照(今天绿,修好之后仍须绿)
# --------------------------------------------------------------------------------------


def test_a_rejected_key_already_skips_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """票面主张的**证伪记录**:401 在当前 main 上已经是 skip,不是 ERROR。

    这条今天绿。它是本票最重要的一条 —— 没有它,上面两条红会被读成「401 还在 ERROR」,
    而实测(.env 里的死 key,`uv run pytest tests/experiment/test_replay_decisions_golden.py`)
    是 2 skipped / 0 error。修复只是把这条绿从**继承的巧合**变成**写明的意图**。
    """
    _wire_401(monkeypatch, tmp_path)

    with pytest.raises(pytest.skip.Exception):
        _fixture_body()()


def test_the_missing_key_path_still_skips_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """阳性对照,钉住修复不许打破的那一侧:**没有** key 时照旧 skip。

    把兜底从 `RuntimeError` 收窄到 `BaselineAuthError` 会顺手丢掉这条 —— 没 key 时
    `ensure_remote_baseline` 抛的是一个**朴素的** `RuntimeError`,不是 auth 类。

    空串而不是 delenv:环境层压过开发机的 .env,探针才在有真 key 的机器上仍然密闭。
    """
    monkeypatch.setenv("EODHD_API_KEY", "")
    monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "empty_cache"))
    settings.cache_clear()

    with pytest.raises(pytest.skip.Exception) as excinfo:
        _fixture_body()()

    assert "EODHD_API_KEY" in str(excinfo.value)


def test_the_ci_canary_opts_out_of_the_courtesy_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """阳性对照:`QUANT_BASELINE_STRICT` 下,被拒的凭据必须照旧**炸**,不许 skip。

    与 `tests/conftest.py` 的闸同一个开关(qs-wm55 / qs-e1nu.15):把 401 转成 skip 对开发机
    是对的,对那个「唯一的死 key 探测器」是把警报器关掉。本文件不在那个 job 的收集范围里,
    所以这条今天是惰性的 —— 但「same convention」若只实现一半,就又造出了本票在修的那种
    「docstring 说一套、代码做另一套」。
    """
    _wire_401(monkeypatch, tmp_path)
    monkeypatch.setenv("QUANT_BASELINE_STRICT", "1")

    with pytest.raises(BaselineAuthError):
        _fixture_body()()


def test_a_warm_cache_asks_the_vendor_nothing_positive_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """阳性对照:探针跑的**确实是** fixture 的函数体,而且它不是「什么都 skip」。

    缓存齐了就直接返回 None —— 没有这一条,上面几条 `pytest.raises` 可能只是因为
    `_fixture_body()` 拿到了一个恒抛的东西,那样探针从来没有能力答对。
    """
    monkeypatch.setattr(golden, "_baseline_cache_ready", lambda: True)

    def _must_not_be_called(*_a: Any, **_kw: Any) -> Path:
        raise AssertionError("缓存已就绪时不许碰 vendor")

    monkeypatch.setattr("quant.data.provision.ensure_remote_baseline", _must_not_be_called)

    assert _fixture_body()() is None


def test_the_401_wiring_really_produces_an_auth_error_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """阳性对照:探针塞进去的 401 **确实**穿过真 provision 路径变成 `BaselineAuthError`。

    没有这一条,上面那几条 skip 可能是别的原因造成的(比如空缓存路径先炸了),
    探针便一直在量别的东西 —— qs-ge8a 的教训。
    """
    _wire_401(monkeypatch, tmp_path)
    from quant.data.provision import ensure_remote_baseline

    with pytest.raises(BaselineAuthError) as excinfo:
        ensure_remote_baseline()

    assert excinfo.value.status == 401
    assert _PROBE_KEY not in str(excinfo.value)


def test_the_exception_shapes_explain_both_the_regression_and_its_repair_positive_control() -> None:
    """阳性对照,把整条因果钉成可执行的:三个 `issubclass` 就是这张票的全部历史。

    * `requests.HTTPError` **不是** `RuntimeError`(它继承 `OSError`)-> #637 之前 401
      穿过兜底、fixture 抛出非 `Skipped` 异常 -> W2/W3 看到的 2 个 ERROR;
    * `BaselineAuthError` **是** `RuntimeError` -> #637 之后同一条兜底顺手接住了它,
      本文件一行没改就"好了";
    * `RawUnavailableError` **也是** `RuntimeError` 且**不是** `BaselineAuthError`
      -> 同一条兜底同时也接住了它该放过去的东西,这才是还没修的那半。

    这条今天绿、修好之后也绿:它记录的是类型关系,不是本文件的行为。哪天有人把
    `BaselineAuthError` 从 `RuntimeError` 上摘下来(它本来就不太像一个 runtime error),
    第二条会红 —— 那正是该回来确认修复没有退回巧合的时刻。
    """
    assert not issubclass(requests.HTTPError, RuntimeError)
    assert issubclass(BaselineAuthError, RuntimeError)
    assert issubclass(RawUnavailableError, RuntimeError)
    assert not issubclass(RawUnavailableError, BaselineAuthError)


def test_a_fixture_that_raises_anything_else_is_an_error_positive_control() -> None:
    """阳性对照,钉住 skip / ERROR 的判据本身:`pytest.skip()` 抛的是 `Skipped`,
    它继承 `BaseException` 而不是 `Exception` —— 所以 fixture 里的 `except RuntimeError`
    不会误吞掉它,而任何**别的**异常从 fixture 里逃出去就是 ERROR。

    上面所有 `pytest.raises(pytest.skip.Exception)` 与 `pytest.raises(RawUnavailableError)`
    的对立,全部建立在这一条上;不写出来的话它只是一句注释。
    """
    assert issubclass(pytest.skip.Exception, BaseException)
    assert not issubclass(pytest.skip.Exception, Exception)
    assert not issubclass(RawUnavailableError, pytest.skip.Exception)
