"""EODHD 凭据泄漏的四条残余(qs-e1nu.18):异常链 / 第四模块 / 正则引号 / OSError 缓存。

来自 qs-wm55(#637)的 re-review N1-N4。#637 修好的是**顶层消息**——`str(exc)` 里
`api_token=<key>` 已经变成 `api_token=***`,那条不许回归(本文件的阳性对照钉住它)。
残下的四条是同一个泄漏面上 #637 没够到的部分。

## N1 [MED] 顶层干净,链上还挂着明文

`requests` 的传输失败不是一个异常,是**一串**。`HTTPAdapter.send` 在
`except MaxRetryError as e:` 里 `raise ConnectionError(e, request=...)`——没有 `from`——
于是 urllib3 的原件挂在 `__context__` 上。而带 `api_token=<key>` 的 URL 就住在**那个
urllib3 对象**里,不在顶层的 args 里。就地改写 `exc.args` 只重写了顶层,一跳
`__context__` 之外的明文原封不动;而 pytest / CI / 粘贴出来的 traceback 打印的是**整条链**。

实测(修复前,`EODHDEODSource` 走一遍传输失败):顶层 `str(exc)` 命中 0 次,
`traceback.format_exception` 的整链渲染命中 1 次。**这一条泄漏的是活 key**——传输失败在
key 还有效时就会发生,不像 401 那样只在 key 已经死了之后。

`provision.py` 的注释自称是「EVERY vendor 都要穿过的那道缝」,所以适配器与 provision
两个点都要断言。

N1 有**两半**,修法也是两层。实测(真 requests+urllib3 打一个关着的本地端口,适配器路径,
`--tb=long`):`origin/main` 渲染出 **12** 次,本分支加上链式脱敏后 **11** 次,再加报告 hook
**0** 次;裸 `requests.get`(绕开所有适配器)13 → 0。

| 载体 | 计数 | 关它的那一层 |
|---|---|---|
| 异常**消息**的 `__context__` 那一跳 | 12 次里的 1 次(顶层那次 #637 已经关掉) | `redact_exception_chain`(生产代码) |
| pytest 打印的**帧实参** | 剩下的 11 次 | `tests/conftest.py` 的报告脱敏 hook |

第二半不可能由脱敏异常对象来关:EODHD 用 query string 鉴权 ⇒ 请求层握着的**就是**明文,
那不是我们的异常,是 urllib3/requests 的栈帧实参(`url=` / `params=` / literal 请求字节)。
唯一的结构性根治是把凭据挪出 query string(需要 vendor 支持 header 鉴权)。
**SecretStr 关不掉其中任何一次** —— `requests` 必须拿到明文才能鉴权,`params` 里注定是
明文;SecretStr 关的是 `repr(settings())` / pydantic `ValidationError` 那条**另外**的向量
(那正是 qs-08h7 给它的范围)。

## N2 [LOW-MED] 第四个持凭据的模块从没设防

`macro/sources/eodhd_indicator_src.py:72` 的 `requests.get(params 含 api_token)` **没有
try**。另外三个 EODHD 模块都按「持凭据的模块负责不让它进文本」设了防,这个漏了;传输异常
原样逃逸到调用方,带着完整 query string。

## N3 [LOW] 正则的值字符类把引号排除掉了

`_SECRET_IN_TEXT` 的值段是 `[^&\\s"'<>]+`——**引号在排除集里**,所以带引号的形态一个字符
都匹配不上,整条原样透出。而 pydantic 的真 repr 恰好就是带引号的:
`eodhd_api_key='s3cr3t-live'`(实测)。JSON / dict 形态用的是 `:` 不是 `=`,也全透。

同一条的另一半在测试里:`tests/core/test_config.py::test_a_prefixed_identifier_is_covered`
的 docstring 声称覆盖「config repr」,但它喂的是 `Settings(EODHD_API_KEY=s3cr3t-live, …)`
——**真 repr 不会产出这个形态**(真 repr 是小写字段名 + 单引号)。测试给的是假信心:
docstring 承诺的那个形态,当时正好是唯一漏的那个。

## N4 [LOW] 记录性——`args` 就地改写在 OSError 上会静默失效

`requests.RequestException` 继承 `OSError`。OSError 用 **>=2 个位置参**构造时会把前两个
缓存进 `errno` / `strerror`,而 `OSError.__str__` 读的是**那两个属性**,不是 `args`
——于是「改 args 来脱敏」这个惯用法**一声不响地什么都没做**。实测:

    e = requests.RequestException("leak api_token=LIVEKEY", "second arg")
    e.args = ("REDACTED", "REDACTED2")
    str(e)  # '[Errno leak api_token=LIVEKEY] second arg'  <- 明文还在

**今天不可达**:`requests` 自己恒用单个位置参构造,所以没有活的泄漏路径。记录它是因为
`provision.py` 的注释把那道缝自称为「EVERY vendor 都会穿过」的——那句承诺覆盖了将来某个
用两个位置参构造异常的 vendor,而对它这个惯用法是无效的。本文件按「别硬造」记录机制,
并钉住脱敏助手对这种形态也要有效。

## 零网络

四条全部构造异常对象或纯文本,`requests.get` 在缝上被换掉,没有任何真实请求。用的 key
是探针自造的假串。
"""

from __future__ import annotations

import contextlib
import importlib.util
import traceback
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn
from unittest.mock import patch

import pandas as pd
import pytest
import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError

from quant.core.symbols import Symbol
from quant.data.base import DataSource

#: 探针自造的假凭据。所有断言问的都是同一个问题:这个串有没有出现在人会读到的文本里。
LIVE_KEY = "LIVE-KEY-6f3a9c2d"

_URL_WITH_KEY = f"https://eodhd.com/api/eod/AAPL.US?api_token={LIVE_KEY}&fmt=json&period=d"
_SYMBOL = Symbol(market="us", kind="stock", code="AAPL")
_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 5, tzinfo=UTC)


def _raise_transport_failure(*_args: Any, **_kwargs: Any) -> NoReturn:
    """复刻 ``requests`` 对连接失败真正构造出来的那个异常对象。

    ``HTTPAdapter.send`` 捕到 urllib3 的 ``MaxRetryError`` 后,在 ``except`` 块**内部**
    `raise ConnectionError(e, request=...)` 且不带 ``from`` —— 于是原件落在 ``__context__``
    而不是 ``__cause__``。带 key 的 URL 在 urllib3 那个对象里,这正是「只改顶层 args」够不到
    的地方。
    """
    try:
        raise MaxRetryError(None, _URL_WITH_KEY, reason=NewConnectionError(None, "conn refused"))  # type: ignore[arg-type]
    except MaxRetryError as inner:
        raise requests.ConnectionError(inner)  # noqa: B904 — requests 自己就是这么再抛的


def _raise_401(*_args: Any, **_kwargs: Any) -> Any:
    """401 应答:#637 已修好的那条路径(阳性对照用)。"""
    resp = requests.Response()
    resp.status_code = 401
    resp.url = _URL_WITH_KEY
    resp.reason = "Unauthorized"
    return resp


def _load_suite_conftest() -> ModuleType:
    """把 `tests/conftest.py` 当普通模块**新鲜**载入,直接驱动它的 hook。

    刻意不 `import tests.conftest`(沿用 test_qs_wm55.py 的做法):那会拿到 pytest 已经装载
    的同一个模块对象,连同它的会话级全局 —— 断言就依赖于执行顺序了。
    """
    path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("qs_e1nu_18_conftest_copy", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Report:
    """鸭子型 `pytest.TestReport`:hook 只碰 `longrepr` / `wasxfail` / `sections` 三个属性。

    `when` 只为 `_pytest.terminal._folded_skips` 而在 —— 那条探针把报告喂给 pytest 自己的
    折叠器,断言的是 pytest 的要求,不只是我们的输出形状。
    """

    when = "call"

    def __init__(
        self,
        longrepr: object,
        *,
        wasxfail: str | None = None,
        sections: list[tuple[str, str]] | None = None,
    ) -> None:
        self.longrepr = longrepr
        if wasxfail is not None:
            self.wasxfail = wasxfail
        self.sections = sections if sections is not None else []


def _report_through_the_hook(longrepr: object) -> _Report:
    """把一份报告喂给 `tests/conftest.py` 的 wrapper hook,拿回它改完的样子。

    wrapper hook 的协议是「`report = yield`,然后 `return report`」,所以手动驱动 =
    `next()` 推到 yield,再 `send()` 把报告塞进去;生成器随即 `StopIteration` 收尾。
    """
    return _through_the_hook(_Report(longrepr))


def _through_the_hook(report: _Report) -> _Report:
    """同上,但接受一份已经装配好的报告(带 `wasxfail` / `sections`)。"""
    hook = _load_suite_conftest().pytest_runtest_makereport(item=None, call=None)
    next(hook)
    with contextlib.suppress(StopIteration):
        hook.send(report)
    return report


def _rendered_chain(exc: BaseException) -> str:
    """pytest / CI / 粘贴出来的 traceback 真正会打印的东西:**整条链**。

    ``traceback.format_exception`` 默认 ``chain=True``,会跟着 ``__cause__`` /
    ``__context__`` 一路渲染下去 —— 这就是为什么「顶层干净」不等于「没泄漏」。
    """
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


# ---------------------------------------------------------------------------
# N1 · 传输类异常的整条链都不许带明文
# ---------------------------------------------------------------------------


def test_the_adapter_does_not_leak_the_key_through_the_exception_chain() -> None:
    """qs-e1nu.18(N1):`EODHDEODSource` 的传输失败,整链渲染里不许出现 key。

    立票时红:顶层 0 次、整链 1 次 —— 明文在 ``__context__`` 挂着的 urllib3 原件里。
    """
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    src = EODHDEODSource(api_key=LIVE_KEY)
    with (
        patch("requests.get", _raise_transport_failure),
        pytest.raises(requests.RequestException) as caught,
    ):
        src.fetch_bars(_SYMBOL, _START, _END)

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, f"活 key 出现在整链渲染里 {rendered.count(LIVE_KEY)} 次"


def test_the_provision_seam_does_not_leak_the_key_through_the_exception_chain(
    tmp_path: Any,
) -> None:
    """qs-e1nu.18(N1):provision 那道「EVERY vendor」的缝也要脱敏**整条链**。

    这里故意用一个自造的 source 而不是 `EODHDEODSource` —— 适配器自己也脱敏,让它参与会
    把 provision 的守卫是否有效遮住。注释承诺的是「包括以后才加进来的 vendor」,那就得由
    provision 这一层独立成立。
    """
    from quant.data.provision import ensure_remote_baseline

    class _TransportFailingSource(DataSource):
        name = "probe_transport_failure"
        supported_markets = ("us.stock",)

        def fetch_bars(
            self,
            symbol: Symbol,
            start: datetime,
            end: datetime,
            timeframe: str = "1d",
        ) -> pd.DataFrame:
            _raise_transport_failure()

    with pytest.raises(requests.RequestException) as caught:
        ensure_remote_baseline(
            root=tmp_path,
            universe=[{"code": "AAPL", "start": "2024-01-01"}],
            end=_END,
            source=_TransportFailingSource(),
        )

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, f"活 key 出现在整链渲染里 {rendered.count(LIVE_KEY)} 次"


def test_pytest_does_not_render_the_key_out_of_a_frame_argument() -> None:
    """qs-e1nu.18(N1,另一半):脱敏异常**消息**关不掉的那条 —— pytest 打印的**帧实参**。

    ticket 说的「urllib3 帧实参」是这条:key 在 URL 里,是因为 EODHD 用 query string 鉴权,
    于是请求层握着的就是明文,`redact_exception_chain` 再彻底也够不到 —— 那不是异常对象,
    是**别人栈帧的实参**。实测(真 requests+urllib3,连一个关着的本地端口):
    整份 pytest long 渲染里 key 出现 **12 次**,链式脱敏关掉其中 1 次(`__context__` 那一跳的
    消息;顶层那次 #637 已经关掉),剩下 11 次是 urllib3 的 `url=` / requests 的
    `params=`/`kwargs=` / 以及 literal 的 HTTP 请求字节。

    本条零网络地复现同一个载体:构造一个签名与 `requests.sessions.Session.request` 同形的
    栈帧(`url` 一个字符串实参 + `params` 一个 dict 实参),让 pytest **自己的**渲染器渲染,
    再问报告层脱敏关不关得掉。断言自带阳性对照 —— 先钉住「不脱敏时它确实印出来了」,
    否则这条测试永远没有能力答错。

    `params` 那个实参是关键:它渲染成 `{'api_token': '…'}` —— **映射 + 引号**形态,正是
    N3 那条正则盲区。两条修法在这里合流:没有 N3 的引号/冒号支持,报告层脱敏只能擦掉 URL
    那半边,dict 那半边照印不误。
    """
    from quant.config import redact_secrets

    def _frame_shaped_like_requests(url: str, params: dict[str, str]) -> None:
        raise RuntimeError("transport failed")

    try:
        _frame_shaped_like_requests(_URL_WITH_KEY, {"api_token": LIVE_KEY, "fmt": "json"})
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    rendered = str(excinfo.getrepr(style="long", funcargs=True, chain=True))
    assert rendered.count(LIVE_KEY) >= 2, "前提失效:pytest 不再打印帧实参,这条可以删"

    assert LIVE_KEY not in redact_secrets(rendered)


def test_the_suite_report_hook_actually_scrubs_a_leaking_report() -> None:
    """qs-e1nu.18(N1,另一半的接线):上面那个能力必须**装上了**,不是仅仅存在。

    直接驱动 `tests/conftest.py` 的 wrapper hook —— 能力在 `redact_secrets` 里、接线在
    conftest 里,两者分开断言,少一个都会让报告继续印明文。
    """
    report = _report_through_the_hook(f"url = '/api/eod/AAPL.US?api_token={LIVE_KEY}&fmt=json'")

    assert LIVE_KEY not in str(report.longrepr)


def test_the_report_hook_leaves_an_innocent_report_untouched() -> None:
    """阳性对照:不含凭据的失败报告必须**原封不动** —— 包括保留 pytest 的富对象。

    把每一份失败报告都拍平成字符串会让整套失败诊断掉一个档次;这条钉住重写是**有条件**的。
    """
    original = object()

    report = _report_through_the_hook(original)

    assert report.longrepr is original


def test_the_401_path_stays_clean() -> None:
    """阳性对照:#637 修好的 401 顶层路径必须保持 0 次 —— 本票不许把它改回去。"""
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    src = EODHDEODSource(api_key=LIVE_KEY)
    with patch("requests.get", _raise_401), pytest.raises(requests.RequestException) as caught:
        src.fetch_bars(_SYMBOL, _START, _END)

    assert LIVE_KEY not in str(caught.value)
    assert LIVE_KEY not in _rendered_chain(caught.value)


# ---------------------------------------------------------------------------
# N2 · 第四个持凭据的模块
# ---------------------------------------------------------------------------


def test_the_indicator_source_redacts_a_transport_failure() -> None:
    """qs-e1nu.18(N2):`EODHDIndicatorSource` 的传输异常不许原样带着 query string 逃逸。

    立票时红:`_get` 的 `requests.get` 根本没有 try,异常直穿调用方。
    """
    from quant.data.macro.sources.eodhd_indicator_src import EODHDIndicatorSource

    src = EODHDIndicatorSource(api_key=LIVE_KEY)
    with patch("requests.get", _raise_transport_failure), pytest.raises(Exception) as caught:
        src.gdp()

    rendered = _rendered_chain(caught.value)
    assert LIVE_KEY not in rendered, f"活 key 出现在整链渲染里 {rendered.count(LIVE_KEY)} 次"


def test_the_indicator_source_still_names_the_endpoint_on_403() -> None:
    """阳性对照(N2):设防不许把这个模块「计划未开通」的自解释语义吃掉。"""
    from quant.data.macro.base import MacroAccessError
    from quant.data.macro.sources.eodhd_indicator_src import EODHDIndicatorSource

    def _resp_403(*_a: Any, **_k: Any) -> Any:
        resp = requests.Response()
        resp.status_code = 403
        resp.url = _URL_WITH_KEY
        return resp

    src = EODHDIndicatorSource(api_key=LIVE_KEY)
    with patch("requests.get", _resp_403), pytest.raises(MacroAccessError) as caught:
        src.gdp()

    assert "macro-indicator" in str(caught.value)


# ---------------------------------------------------------------------------
# N3 · 正则的引号盲区
# ---------------------------------------------------------------------------


def test_the_real_settings_repr_is_redacted() -> None:
    """qs-e1nu.18(N3):用**真的** `repr(Settings(...))`,不是手打的近似形态。

    立票时红。手打形态是这条缺陷的成因:`test_a_prefixed_identifier_is_covered` 喂的是
    `EODHD_API_KEY=…`(无引号),而 pydantic 真正产出的是 `eodhd_api_key='…'`(小写 + 单
    引号),偏偏引号被值字符类排除 —— 于是「已覆盖 config repr」的说法从来没被验证过。
    这条断言从真 repr 取材,它无法再跟 pydantic 的实际输出漂移。
    """
    from quant.config import Settings, redact_secrets

    rendered = repr(Settings(eodhd_api_key=LIVE_KEY))
    assert LIVE_KEY in rendered, "前提失效:真 repr 不再包含该字段,这条断言要重写"

    assert LIVE_KEY not in redact_secrets(rendered)


@pytest.mark.parametrize(
    "text",
    [
        f"eodhd_api_key='{LIVE_KEY}'",  # pydantic repr
        f'{{"eodhd_api_key": "{LIVE_KEY}"}}',  # JSON
        f"{{'api_token': '{LIVE_KEY}'}}",  # dict repr
        f'api_token="{LIVE_KEY}"',  # 双引号 query 形态
    ],
)
def test_the_quoted_and_mapping_shapes_are_redacted(text: str) -> None:
    """qs-e1nu.18(N3):带引号的、以及用 `:` 分隔的映射形态,都要脱敏。"""
    from quant.config import redact_secrets

    assert LIVE_KEY not in redact_secrets(text)


def test_innocent_text_is_still_returned_verbatim() -> None:
    """阳性对照(N3):放宽了分隔符之后,不带凭据的文本仍然一个字都不许改。"""
    from quant.config import redact_secrets

    msg = "500 Server Error: for url: https://eodhd.com/api/eod/AAPL.US?fmt=json"

    assert redact_secrets(msg) == msg


# ---------------------------------------------------------------------------
# N4 · 记录性:OSError 缓存住的 errno/strerror
# ---------------------------------------------------------------------------


def test_rewriting_args_is_silently_a_noop_on_a_two_arg_oserror() -> None:
    """qs-e1nu.18(N4)记录性:钉住机制本身,不制造一条今天并不存在的泄漏。

    `requests` 今天恒用单个位置参构造,所以这条**没有活的泄漏路径**。它被记录下来,是因为
    `provision.py` 把那道缝自称为「EVERY vendor 都会穿过」——那句承诺对一个用两个位置参
    构造异常的将来 vendor 是不成立的。
    """
    exc = requests.RequestException(f"unreachable: api_token={LIVE_KEY}", "second arg")

    exc.args = ("REDACTED", "REDACTED-2")

    # `OSError.__str__` 读的是构造时缓存的 errno/strerror,不是 args —— 明文还在。
    assert LIVE_KEY in str(exc), "前提变了:requests/CPython 不再缓存 errno,这条记录可以删"


def test_the_redaction_helper_also_covers_the_two_arg_oserror_shape() -> None:
    """qs-e1nu.18(N4):脱敏助手对上面那个形态也必须有效(消息重建,而非只改 args)。"""
    from quant.config import redact_exception_chain

    exc = requests.RequestException(f"unreachable: api_token={LIVE_KEY}", "second arg")

    redact_exception_chain(exc)

    assert LIVE_KEY not in str(exc)
    assert LIVE_KEY not in _rendered_chain(exc)


# ---------------------------------------------------------------------------
# 修复轮(独立复审的 F1-F6):上面那一版**两个头牌机制在默认开发环境下都失效**
# ---------------------------------------------------------------------------
#
# F1 漏脱敏:pytest 对断言比较解释做**语法高亮**,转义码烙在 `ExceptionChainRepr.lines` 里,
#   `str(longrepr)` 原样带出来;而分隔符组跨不过 `\x1b[39;49;00m` ⇒ key 逐字打印。默认
#   `--color=auto` 在任何真终端里都会触发,`PY_COLORS=1` / `FORCE_COLOR=1` 更是**无视
#   `--color`**(`_pytest._io.terminalwriter.should_do_markup` 只读 env 与 isatty)。
#   实测(修复前,11 条泄漏探针 x 5 种 tb 风格):`--color=no` 4 次、开色 5 次;修复后全 0。
# F2 过脱敏:`['\"]?\s*[=:]\s*` 里的 `\s` 能匹配**换行**、且接受裸 `:` ⇒ 普通源码被改写。
#   `origin/main` 的 src+tests(17 万行)实测 113 行(main 的 `=`-only 正则只中 20 行),含死 key 金丝雀
#   自己的源码行。收紧后 65 行,比 main 多出来的 45 行全是 `api_key="…"`,正是 N3 要覆盖的形态。
# F3 skip 的 `longrepr` 是三元组 `(path, lineno, reason)`,拍平成 str 会打爆 pytest 自己的
#   `assert isinstance(..., tuple)` —— 实测两个断言点:`-ra` 路径的 `_folded_skips`,以及
#   `-v` 路径的 `_get_raw_skip_reason`(后者是 **INTERNALERROR,整跑中途夭折**)。
# F4(i) 拍平成 `str` 会让 `-ra` 摘要退化:`_get_line_with_reprcrash_message` 对 `str` 特判,
#   把**整条 traceback**当摘要截断显示。保留一个(已脱敏的)`reprcrash` 就能修回来。
# F6 xfail/xpass 的 reason 走 `rep.wasxfail`,完全绕过 `longrepr`。
# 另外(本轮自查发现,不在复审清单里):`report.sections`(捕获的 stdout/stderr/log)从来
#   没被脱敏过,而 `urllib3.connectionpool` 打的日志里就带着完整 query string。


#: pytest 的断言比较 diff 被 pygments 逐 token 上色之后的样子 —— 它就是这样进
#: `ExceptionChainRepr.lines`,于是也就是这样从 `str(longrepr)` 出来的。
_ANSI_MAPPING_DIFF = (
    "\x1b[0m{\x1b[33m'\x1b[39;49;00m\x1b[33mapi_token\x1b[39;49;00m"
    "\x1b[33m'\x1b[39;49;00m: \x1b[33m'\x1b[39;49;00m"
    f"\x1b[33m{LIVE_KEY}\x1b[39;49;00m\x1b[33m'\x1b[39;49;00m}}"
)
#: 同一份**内容**,只是没上色。差别只在颜色,不在凭据。
_PLAIN_MAPPING_DIFF = f"{{'api_token': '{LIVE_KEY}'}}"


def test_a_syntax_highlighted_credential_defeats_the_plain_filter() -> None:
    """qs-e1nu.18(F1)阳性对照:先钉住**机制**,否则下一条测试没有能力答错。

    这不是「脱敏没做」,是「脱敏够不到」:转义码把 `api_token` 和它的值切开,分隔符组跨不过去。
    """
    from quant.config import redact_secrets

    assert LIVE_KEY in redact_secrets(_ANSI_MAPPING_DIFF)
    # 同一份内容不上色就关得掉 —— 所以漏的原因确实是转义,不是别的什么
    assert LIVE_KEY not in redact_secrets(_PLAIN_MAPPING_DIFF)


def test_the_terminal_filter_sees_through_syntax_highlighting() -> None:
    """qs-e1nu.18(F1):带颜色的凭据必须照样关掉。"""
    from quant.config import redact_terminal_text

    assert LIVE_KEY not in redact_terminal_text(_ANSI_MAPPING_DIFF)


def test_coloured_text_without_a_credential_keeps_its_colour() -> None:
    """qs-e1nu.18(F1)阳性对照:剥转义只发生在**确实带凭据**的文本上。

    否则「无辜报告原样不动」就成了「无辜报告掉颜色」—— 换一个降级而已。
    """
    from quant.config import redact_terminal_text

    innocent = "\x1b[31mAssertionError\x1b[0m: 1 != 2"

    assert redact_terminal_text(innocent) == innocent


def test_the_report_hook_scrubs_a_syntax_highlighted_report() -> None:
    """qs-e1nu.18(F1)接线:能力在 `redact_terminal_text` 里,hook 必须真的用它。"""
    report = _report_through_the_hook(f"E   assert {_ANSI_MAPPING_DIFF} != ...")

    assert LIVE_KEY not in str(report.longrepr)


@pytest.mark.parametrize(
    "source_line",
    [
        "def helper(api_key: str | None = None, timeout: float = 20.0) -> str:",
        "    token = str(api_key).strip().lower()",
        "if not settings().eodhd_api_key:\n    raise RuntimeError(",
        "Missing token:\nSee docs for how to configure it",
        '    eodhd_api_key: str = ""',
    ],
)
def test_a_traceback_without_a_credential_is_not_rewritten(source_line: str) -> None:
    """qs-e1nu.18(F2):不含凭据的源码行,出现在 traceback 里也必须**一个字都不改**。

    第三条是活的仓内路径:`tests/conftest.py` 的死 key 金丝雀(qs-e1nu.15)。放宽的分隔符
    把它渲染成 `…:\\n    *** RuntimeError(` —— 吞掉了下一行的第一个词。一个会篡改它所保护的
    traceback 的脱敏器,已经不是安全设施了。
    """
    from quant.config import redact_secrets

    assert redact_secrets(source_line) == source_line


def _collect_report_through_the_hook(longrepr: object) -> _Report:
    """同上,但走 `pytest_make_collect_report` —— **收集期**报告走的是另一条 hook。"""
    report = _Report(longrepr)
    hook = _load_suite_conftest().pytest_make_collect_report(collector=None)
    next(hook)
    with contextlib.suppress(StopIteration):
        hook.send(report)
    return report


def test_a_collection_time_failure_is_scrubbed_too() -> None:
    """本轮自查(不在复审清单里):模块**导入期**炸掉,`pytest_runtest_makereport` 根本不会被调。

    那种失败产出的是 `CollectReport`,由 `pytest_make_collect_report` 造。实测(一个 import 期
    `raise RuntimeError(f"… {带 key 的 URL}")`,**key 从环境变量取**,不让源码字面量灌水):
    收集错误段 `origin/main` **1** 次 → 接线后 **0** 次;warnings summary 两边都是 1 次,
    那条由 `pytest_terminal_summary` 从 `warning_message` 渲染,不经过任何 report,够不到。

    今天仓里没有 import 期发网络请求的模块(所以是地雷不是活故障),补它是因为这个 hook
    对外宣称的是「报告级覆盖」,而将来某个适配器测试在 import 期 `requests.get` 就正好落这儿。
    """
    report = _collect_report_through_the_hook(
        f"E   RuntimeError: import-time failure for url: {_URL_WITH_KEY}"
    )

    assert LIVE_KEY not in str(report.longrepr)


def test_an_innocent_collection_report_is_left_alone_positive_control() -> None:
    """阳性对照:收集期也得遵守「无辜报告原对象不动」。"""
    original = object()

    report = _collect_report_through_the_hook(original)

    assert report.longrepr is original


def test_showlocals_does_not_render_the_key_out_of_a_frame_local() -> None:
    """qs-e1nu.18(F2 的另一面,本轮自查):`--showlocals` 是**空格分隔**的凭据形态。

    pytest 把帧局部变量按列对齐印成 ``api_token  = 'LIVE-KEY…'`` —— 标识符和 ``=`` 之间是
    **空白**。收紧分隔符时如果把「引号必须在分隔符**前**」当成规则(复审给的建议写法就是
    `(?:['\\"]\\s*:\\s*)|=`),这一条就会重新漏:实测在一份真的 `--showlocals` 报告上,原文
    43 次、本分支的正则剩 **0** 次、那个变体剩 **1** 次。把那个变体换进去跑**全量 5230 条**:
    只有 1 条老测试变红(`test_ordinary_source_code_is_not_rewritten` 的 `full = {**params,
    "api_token": …}`,抓的是那个变体**过**脱敏,不是**漏**脱敏)——也就是说这条**漏**在补上
    本断言之前,全仓没有任何东西拦得住。所以它得有一条自己的断言,而不是靠正则的注释托着。

    自带阳性对照:先钉住「不脱敏时 pytest 确实把它印出来了」,否则这条永远没有能力答错。
    """
    from quant.config import redact_secrets

    def _frame_with_credential_locals() -> None:
        api_token = LIVE_KEY  # noqa: F841 — 存在本身就是被断言的对象
        raise RuntimeError("transport failed")

    try:
        _frame_with_credential_locals()
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    rendered = str(excinfo.getrepr(style="long", showlocals=True, chain=True))
    assert f"= '{LIVE_KEY}'" in rendered, "前提失效:pytest 不再按 `name = 'value'` 印局部变量"

    assert LIVE_KEY not in redact_secrets(rendered)


def test_a_skip_report_stays_a_triple_pytest_can_fold() -> None:
    """qs-e1nu.18(F3):reason 长得像凭据的 skip 不许打爆整跑。

    pytest 的 skip `longrepr` 是 `(path, lineno, reason)`,而 `_folded_skips`(`-ra` 路径,
    本仓 addopts 默认开)与 `_get_raw_skip_reason`(`-v` 路径)都 `assert isinstance(..., tuple)`。
    拍平成 str ⇒ 从 `console_main` 抛出的未捕获 `AssertionError`,不是优雅降级。
    """
    from _pytest.terminal import _folded_skips

    report = _report_through_the_hook(
        (str(Path(__file__)), 42, f"vendor down, api_token={LIVE_KEY} rotated")
    )

    assert isinstance(report.longrepr, tuple) and len(report.longrepr) == 3
    assert LIVE_KEY not in report.longrepr[2]
    # pytest 自己的折叠器接受它 —— 断言的是 pytest 的要求,不只是我们的输出形状
    assert _folded_skips(Path(__file__).parent, [report])  # type: ignore[arg-type]


def test_the_skip_fold_really_rejects_a_flattened_report_positive_control() -> None:
    """qs-e1nu.18(F3)阳性对照:上一条断言的那个不变量确实是硬的。"""
    from _pytest.terminal import _folded_skips

    with pytest.raises(AssertionError):
        _folded_skips(Path(__file__).parent, [_Report("flattened to a string")])  # type: ignore[arg-type]


def test_a_redacted_report_keeps_a_usable_one_line_summary() -> None:
    """qs-e1nu.18(F4i):脱敏不许把 `-ra` 那行摘要一起弄没。

    `_get_line_with_reprcrash_message` 对 `isinstance(longrepr, str)` 特判 —— 拿**整条
    traceback**当摘要按终端宽度截断,于是 `- BaselineAuthError: …` 退化成 `- def test_cre…`。
    偏偏这条 hook 在 CI 上唯一会触发的失败,就是最需要那行摘要的死 key 金丝雀。
    """

    def _frame_shaped_like_requests(url: str, params: dict[str, str]) -> None:
        raise RuntimeError("transport failed")

    try:
        _frame_shaped_like_requests(_URL_WITH_KEY, {"api_token": LIVE_KEY, "fmt": "json"})
    except RuntimeError:
        excinfo = pytest.ExceptionInfo.from_current()

    report = _report_through_the_hook(excinfo.getrepr(style="long", funcargs=True, chain=True))

    assert LIVE_KEY not in str(report.longrepr)
    assert not isinstance(report.longrepr, str), "str longrepr ⇒ 摘要退化成整条 traceback"
    crash = getattr(report.longrepr, "reprcrash", None)
    assert crash is not None and crash.message == "RuntimeError: transport failed"


def test_captured_output_is_scrubbed_too() -> None:
    """本轮自查(不在复审清单里):`report.sections` 从来没被脱敏过。

    这不是理论上的:`urllib3.connectionpool` 的日志里就带着完整 query string,任何一条
    在 debug 日志开着时失败的测试,都会在「Captured log call」里把 key 重新印一遍。
    """
    report = _through_the_hook(
        _Report(
            "AssertionError: innocent",
            sections=[("Captured log call", f"GET https://eodhd.com/api?api_token={LIVE_KEY}")],
        )
    )

    assert LIVE_KEY not in str(report.sections)


def test_an_xfail_reason_is_scrubbed_too() -> None:
    """qs-e1nu.18(F6):xfail/xpass 的 reason 打的是 `rep.wasxfail`,绕开 `longrepr`。

    把 key 写进 xfail reason 是作者错误,但这个 hook 对外宣称的是「报告级覆盖」。
    """
    report = _through_the_hook(
        _Report(None, wasxfail=f"broken while api_token={LIVE_KEY} is rotated")
    )

    assert LIVE_KEY not in report.wasxfail


def test_a_report_that_refuses_to_render_does_not_kill_the_run() -> None:
    """本轮自查(不在复审清单里):F3 的失败模式还有一个更宽的同类。

    hook 对 `longrepr` 无条件 `str()`,而 pytest 自己**是设防的** ——
    `TestReport.toterminal` 把 `str(longrepr)` 包在 try 里,失败就回落
    `<unprintable longrepr>`。我们在更早一步碰它,异常从报告 hook 里逃出去就是整跑夭折。
    失败方向选**闭**:读不出来的文本就是脱不了敏的文本,那就不渲染它。
    """

    class _Unprintable:
        def __str__(self) -> str:
            raise UnicodeEncodeError("utf-8", "", 0, 1, "nope")

    report = _report_through_the_hook(_Unprintable())

    assert isinstance(report.longrepr, str)
    assert "unprintable longrepr" in report.longrepr


def test_an_innocent_section_is_left_alone_positive_control() -> None:
    """阳性对照:不含凭据的捕获输出必须**原样**(连列表对象都不换)。"""
    sections = [("Captured stdout call", "hello world\n")]

    report = _through_the_hook(_Report(object(), sections=sections))

    assert report.sections is sections


def test_a_note_on_the_exception_is_redacted() -> None:
    """qs-e1nu.18(F5):PEP 678 的 `__notes__` 也被 `traceback` 渲染,也得脱敏。

    修复前的 docstring 声称「every exception reachable from it」,而遍历既不含 notes 也不含
    `ExceptionGroup.exceptions` —— 正是那种会被人当真的过度声称。
    """
    from quant.config import redact_exception_chain

    exc = ValueError("boom")
    exc.add_note(f"while fetching https://eodhd.com/api?api_token={LIVE_KEY}")

    redact_exception_chain(exc)

    assert LIVE_KEY not in _rendered_chain(exc)


def test_a_sub_exception_of_a_group_is_redacted() -> None:
    """qs-e1nu.18(F5):`ExceptionGroup` 的子异常在 `__cause__`/`__context__` 图之外。"""
    from quant.config import redact_exception_chain

    group = ExceptionGroup(
        "batch failed", [ValueError(f"api_token={LIVE_KEY}"), KeyError("unrelated")]
    )

    redact_exception_chain(group)

    assert LIVE_KEY not in _rendered_chain(group)


def test_a_groups_own_message_cannot_be_redacted_in_place() -> None:
    """qs-e1nu.18(F5)记录性:组**自己的**消息够不到,和 N4 的 OSError 是同一个机制。

    `BaseExceptionGroup` 在构造时把 message 缓存进一个**只读**属性,`derive()` 又原样复制它
    —— 改 `args` 是静默无效的。今天没有活的泄漏路径(`requests` 不抛 group),所以按「别硬造」
    只记录机制,并让 docstring 的说法与它一致。
    """
    from quant.config import redact_exception_chain

    group = ExceptionGroup(f"batch api_token={LIVE_KEY}", [ValueError("sub")])

    redact_exception_chain(group)

    assert LIVE_KEY in str(group), "前提变了:组消息不再被缓存住,这条记录可以删,遍历要补上"
    with pytest.raises(AttributeError):
        group.message = "REDACTED"  # type: ignore[misc]
