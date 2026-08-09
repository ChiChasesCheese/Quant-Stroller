"""探针的结局守卫:一条探针不许把自己报成 ``skipped``(ADR-0012 / qs-e1nu.22)。

``quant.probes.probe_shape`` 的 AST 判据只看得见探针文件**自己写出来**的 skip 形状。
qs-e1nu.19 实测的陷阱是另一种:``Skipped`` 由被调用的生产代码抛出,穿过 ``pytest.raises``
(它只拦 ``Exception``)逃出探针体 —— 静态上不可见,而结局是这条主张被记成 skipped,永远绿。

``strict=True`` 的 xfail 裁决的是「红」和「绿(XPASS)」两种结局,**skipped 是它唯一不管的
那一种**。所以这里在结局层面补上另一半:探针的结局只允许 passed / failed / xfailed。

**刻意没有开关。** 一个「这条探针可以 skip」的豁免标记会立刻变成下一条哑探针的藏身处 ——
若环境真的供给不上探针需要的东西,那这条主张就还不是可执行证据,该改成注入/mock,
不该在 CI 上换一行安静的绿。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from quant.probes import silent_skip_verdict

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型
    from collections.abc import Generator


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, Any]:
    report = yield
    # ``wasxfail`` = 这个 skipped 其实是 xfail 的记账方式(pytest 用同一个 outcome 表示),
    # 那是探针**正常工作**的样子,不能拦。
    if report.skipped and not hasattr(report, "wasxfail"):
        report.outcome = "failed"
        report.longrepr = silent_skip_verdict(report.nodeid, str(report.longrepr))
    return report
