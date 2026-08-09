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

import traceback
from datetime import UTC, datetime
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
