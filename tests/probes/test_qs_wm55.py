"""一把**失效**的 key 让 baseline_data 闸从 skip 退化成 ERROR,顺带把 key 印出来(qs-wm55)。

`tests/conftest.py` 的 `pytest_runtest_setup` 只守了一种缺席:**没有 key**。而 `.env` 里躺着
一把**已经失效**的 key 时(qs-08h7:23/23 路由 401),守卫看到 `settings().eodhd_api_key` 非空
就放行,`ensure_remote_baseline()` 一头撞进 401,异常从 setup 里逃出去 —— `tests/cli/test_cli.py`
的两条 baseline 测试报 **ERROR**。对一个纯粹的环境问题来说这是错的诊断:缓存供给不上,与
「没有 key」是同一种处境,该 skip 并说明原因;把它报成 ERROR 只会让整个套件对着一张过期账单常红。

第二处更难看:requests 的 `HTTPError` 消息里带**完整请求 URL**,而我们的 URL 是
`...?api_token=<key>&fmt=json...`。于是一把被拒的 key 变成一把**被公开的** key —— 落进 pytest
输出、CI 日志、和任何一次粘贴出去的 traceback(本票的实测复现里就是这么泄的)。

探针零网络:在 `requests.get` 的缝上塞一个 401 应答,让**真的** provision 路径整条跑一遍
(真 `EODHDEODSource` → 真 `load_bars` → 真 `ensure_remote_baseline` → 真 conftest 闸),
再问闸门放什么出来。用的 key 是探针自己造的假串,真 key 不出现在本文件任何地方。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlencode

import pytest
import requests

from quant.config import settings

#: 探针自己造的凭据串。断言是「这个串不许出现在错误文本里」,所以它必须显眼且唯一。
_PROBE_KEY = "probe-key-9f3a-not-a-real-credential"


def _fake_response(status: int, url: str, params: dict[str, Any]) -> requests.Response:
    """一个真实形状的 requests 应答:`raise_for_status()` 的消息由 status/reason/url 拼出。

    关键是 `url` —— 它带着查询串,查询串带着 `api_token`,这正是泄漏的载体。
    """
    resp = requests.Response()
    resp.status_code = status
    resp.reason = "Unauthorized" if status == 401 else "Internal Server Error"
    resp.url = f"{url}?{urlencode(params)}"
    return resp


def _wire_vendor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: int) -> None:
    """key 在、缓存空、vendor 拒答 —— 本票描述的那台机器。

    缓存必须指向空 tmp:`load_bars` 是 cache-first,开发机上已填充的 `.baseline_cache`
    会让 provision 一次请求都不发,探针就在量别的东西了。
    """
    monkeypatch.setenv("EODHD_API_KEY", _PROBE_KEY)
    monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "empty_cache"))
    settings.cache_clear()

    def _no_network(url: str, **kwargs: Any) -> requests.Response:
        return _fake_response(status, url, dict(kwargs.get("params") or {}))

    monkeypatch.setattr(requests, "get", _no_network)


def _load_gate() -> ModuleType:
    """把 `tests/conftest.py` 作为普通模块**新鲜**载入,直接调它的闸函数。

    刻意不 `import tests.conftest`:那会拿到 pytest 已经装载的同一个模块对象,连同它的
    `_provisioned` 全局 —— 跑全量套件时那个标志可能已经是 True,闸会直接短路,探针便永远绿。
    """
    path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("qs_wm55_conftest_copy", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _MarkedItem:
    """鸭子型 `pytest.Item`:闸只问一句「这条测试带 baseline_data 标记吗」。"""

    def get_closest_marker(self, name: str) -> object | None:
        return object() if name == "baseline_data" else None


def _chain_text(exc: BaseException) -> str:
    """异常链上所有消息 —— 脱敏只脱一层不算脱敏,`raise ... from exc` 会把原文再印一遍。"""
    parts: list[str] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        parts.append(str(cur))
        cur = cur.__cause__ or cur.__context__
    return "\n".join(parts)


@pytest.mark.xfail(
    strict=True, reason="qs-wm55: 401 从 provision 逃出 setup,baseline_data 测试报 ERROR 而非 skip"
)
def test_a_rejected_key_makes_the_baseline_gate_skip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """核心契约:供给不上基线缓存 = skip(带原因),不论原因是 key 缺席还是 key 被拒。"""
    _wire_vendor(monkeypatch, tmp_path, 401)
    gate = _load_gate()

    with pytest.raises(pytest.skip.Exception) as excinfo:
        gate.pytest_runtest_setup(_MarkedItem())

    assert "baseline_data" in str(excinfo.value)
    assert "qs-08h7" in str(excinfo.value), "skip 原因要指向轮换 key 的那张票,否则读者无从下手"


@pytest.mark.xfail(
    strict=True, reason="qs-wm55: HTTPError 消息带完整 URL,api_token=<key> 原样进 pytest 输出"
)
def test_a_rejected_key_never_reaches_the_error_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """第二条主张:被拒的凭据不许出现在任何逃出 provision 的消息里。"""
    _wire_vendor(monkeypatch, tmp_path, 401)
    from quant.data.provision import ensure_remote_baseline

    with pytest.raises((requests.HTTPError, RuntimeError)) as excinfo:
        ensure_remote_baseline()

    text = _chain_text(excinfo.value)
    assert _PROBE_KEY not in text, f"凭据泄漏进错误消息:{text}"
    assert "api_token=***" in text or "api_token" not in text


def test_the_missing_key_path_still_skips_positive_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """阳性对照一(既有行为,必须一直绿):**没有** key 时闸照旧 skip。

    空串而不是 delenv —— 环境层压过开发机的 .env,探针才在有真 key 的机器上仍然是密闭的。
    """
    monkeypatch.setenv("EODHD_API_KEY", "")
    settings.cache_clear()
    gate = _load_gate()

    with pytest.raises(pytest.skip.Exception) as excinfo:
        gate.pytest_runtest_setup(_MarkedItem())

    assert "EODHD_API_KEY" in str(excinfo.value)


def test_an_unmarked_test_is_untouched_positive_control(monkeypatch: pytest.MonkeyPatch) -> None:
    """阳性对照二:闸只管带标记的测试 —— 否则上面几条 skip 说明不了它在**选择性**放行。"""

    class _Unmarked:
        def get_closest_marker(self, name: str) -> object | None:
            return None

    monkeypatch.setenv("EODHD_API_KEY", "")
    settings.cache_clear()

    assert _load_gate().pytest_runtest_setup(_Unmarked()) is None


def test_a_non_auth_vendor_failure_still_fails_loudly_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """阳性对照三,钉住边界:转 skip 的只有 auth 类失败。

    500(以及任何非 401/403)必须继续抛 —— 一道「把所有异常都吞成 skip」的闸会让损坏的
    数据静悄悄地通过,那比 ERROR 坏得多。这条今天绿、修好之后也必须绿。
    """
    _wire_vendor(monkeypatch, tmp_path, 500)
    gate = _load_gate()

    with pytest.raises(requests.HTTPError):
        gate.pytest_runtest_setup(_MarkedItem())


def test_the_leak_detector_sees_a_raw_401_positive_control() -> None:
    """阳性对照四:泄漏检测器(子串搜索)对**已知的**泄漏真的会响。

    没有这一条,上面那条「凭据不在消息里」可能只是因为我构造的 401 根本不带查询串 ——
    那样探针从来没有能力答对(qs-ge8a 的教训)。
    """
    resp = _fake_response(
        401, "https://eodhd.com/api/eod/AAPL.US", {"api_token": _PROBE_KEY, "fmt": "json"}
    )

    with pytest.raises(requests.HTTPError) as excinfo:
        resp.raise_for_status()

    assert _PROBE_KEY in str(excinfo.value)
