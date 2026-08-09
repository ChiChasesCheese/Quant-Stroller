"""CI 的死 key 金丝雀不会叫:`baseline.yml` 没把 `QUANT_BASELINE_STRICT` 交给那个 job(qs-e1nu.15)。

## 缺陷

`baseline-remote` 这个 job 的**全部意义**是监控「远端源与供给管道健康」——它是全仓唯一的
死 key 探测器(每周二 07:23 UTC 的 cron 金丝雀)。而 qs-wm55(#637)把 EODHD 的 401/403
从 ERROR 改成了带原因的 skip:对开发机是对的诊断(供不上缓存 = 与「没有 key」同一种处境),
对这个 job 是**把警报器关掉** —— key 存在但已死时,job 从红变成 green-with-skips,
正好在它该尖叫的时刻报平安。

#637 已经把读取端收进了 `tests/conftest.py`:`QUANT_BASELINE_STRICT` 一旦非空,auth 失败
照旧 `raise` 而不是 `pytest.skip`(见该文件 `pytest_runtest_setup` 里的分支)。
**但开关的另一半在 workflow 里** —— 没有那一行 env,strict 分支在 CI 上永远走不到,
读取端再正确也只是死代码。本票补的就是那一行(`baseline-remote` 跑 pytest 的那一步),
本文件是它的可执行判据。

行为前后:**本地**死 key 照旧 skip(开发机不设这个开关,#637 的礼遇不变);**CI** 上死 key
从 green-with-skips 变回红。没配 secret 的 fork/PR 两边都不变 —— 那一步压根不执行。

## 为什么「workflow 里有这行 env」= 「金丝雀在 CI 会叫」

这条推理链的每一环都已经有人守着,本探针只补最后一环(env 到位):

| 环 | 谁守 |
|---|---|
| strict 非空 ⇒ conftest 对 auth 失败 re-raise 而非 skip | `tests/probes/test_qs_wm55.py::test_the_ci_canary_opts_out_of_the_courtesy` |
| 同一开关在 replay 金样的 provision fallback 上也成立 | `tests/probes/test_qs_e1nu_19.py::test_the_ci_canary_opts_out_of_the_courtesy_positive_control` |
| **env 真的出现在那个 job 跑 pytest 的步骤里** | ← 本文件 |
| 开关名两端拼写一致 | ← 本文件(workflow 的键 == conftest 读的键) |
| 收集到 0 条 ⇒ 响亮失败(pytest exit 5)不被破坏 | ← 本文件 |
| 没有 secret ⇒ 两边照旧 no-op 绿 | ← 本文件 |

下游两条**不复制到这里**:重复实现一遍 401 布线只会让同一条契约有两个会各自漂移的副本。

## 边界

本文件只读 `.github/workflows/baseline.yml` 的文本/结构,零网络、零 vendor、不改 env ——
它问的是「那台 CI 机器会被交给什么环境」,不是「conftest 拿到环境后干什么」(那是上表前两行)。
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from typing import Any

import pytest
import yaml

#: 开关名 —— 两端必须是同一个字符串,拼错的那一半会安静地失效(见同名一致性那条测试)。
_SWITCH = "QUANT_BASELINE_STRICT"
#: 被门的 job:workflow 里唯一真的会去问 vendor 的那个。
_JOB = "baseline-remote"
#: 仓库根 —— tests/probes/<file> 往上两级。
_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _ROOT / ".github" / "workflows" / "baseline.yml"
#: conftest 读的是 `os.environ.get(...)` 的**真值**,于是 `"0"` / `"false"` 会把 strict
#: **打开**,而写下它们的人显然以为自己关掉了。禁掉这些看起来像"关"的值,让文件不能说谎。
_FALSY_LOOKING = frozenset({"", "0", "false", "no", "off", "none", "null"})


def _workflow_doc(path: Path = _WORKFLOW) -> dict[str, Any]:
    """解析 workflow。

    注意 PyYAML 是 YAML 1.1:`on:` 会被解析成布尔键 `True`,不是字符串 `"on"` —— 本文件
    不断言触发条件,但下一个想断言的人会踩这一脚。
    """
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict), f"{path} 不是一个 mapping"
    return doc


def _job(doc: dict[str, Any], name: str = _JOB) -> dict[str, Any]:
    jobs = doc.get("jobs") or {}
    assert name in jobs, f"workflow 里没有 job `{name}`(现有:{sorted(jobs)})"
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _pytest_step(job: dict[str, Any]) -> dict[str, Any]:
    """job 里真的调起 pytest 的那一步 —— env 挂在别处都不算数。"""
    steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]
    running = [s for s in steps if "pytest" in str(s.get("run") or "")]
    assert len(running) == 1, f"预期恰好一步跑 pytest,实际 {len(running)} 步"
    return running[0]


def _effective_env(
    doc: dict[str, Any], job: dict[str, Any], step: dict[str, Any]
) -> dict[str, str]:
    """GitHub Actions 交给这一步进程的环境:workflow < job < step,后者覆盖前者。

    三层都要收:把 env 写在 job 上和写在 step 上对被测行为**等价**,只认一层的检测器会
    对一次完全正确的改法报假红(而假红最终会被人关掉)。
    """
    env: dict[str, str] = {}
    for scope in (doc, job, step):
        for key, value in (scope.get("env") or {}).items():
            env[str(key)] = str(value)
    return env


def _gate_string_literals(path: Path) -> set[str]:
    """`tests/conftest.py` 里 `pytest_runtest_setup` **函数体内**出现的所有字符串字面量。

    用 AST 不用正则/子串:全文 grep 会把 docstring 或注释里提到的开关名算成"读了它",
    而本探针要问的恰恰是**闸函数自己**读没读 —— 注释里写着的开关不会生效。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "pytest_runtest_setup":
            return {
                n.value
                for n in ast.walk(node)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            }
    raise AssertionError("tests/conftest.py 里找不到 pytest_runtest_setup")


def test_the_ci_canary_runs_under_the_strict_switch() -> None:
    """主张:跑 baseline e2e 的那一步必须携带 strict 开关,且值不能是「看起来像关」的串。

    没有它,#637 之后 CI 上的 present-but-dead key 会走 skip 分支 —— job 绿、cron 每周
    准时报平安,而它唯一该报的事情(vendor/管线健康)正在坏着。

    本票的修复里已转绿,`xfail(strict=True)` 随之摘除(红的那一版在提交历史里);
    它从此是永久的回归守卫 —— 谁把那一行 env 删掉,这里立刻红。
    """
    doc = _workflow_doc()
    job = _job(doc)
    env = _effective_env(doc, job, _pytest_step(job))

    assert _SWITCH in env, f"{_JOB} 跑 pytest 的那一步没有 {_SWITCH};现有 env:{sorted(env)}"
    assert env[_SWITCH].strip().lower() not in _FALSY_LOOKING, (
        f"{_SWITCH}={env[_SWITCH]!r}:conftest 读的是真值,这个值会把 strict **打开**,"
        '但读到它的人会以为是关的 —— 用 "1"'
    )


def test_the_switch_name_matches_the_one_the_gate_reads() -> None:
    """两端同名:workflow 写的键必须**就是** conftest 闸函数读的那个。

    这是整条链上最安静的失效点 —— `QUANT_BASELINE_STRICT` 拼成 `QUANT_BASELINE_STRICT_MODE`,
    workflow 依然合法、conftest 依然合法、job 依然绿,而金丝雀依然不会叫。没有任何一侧的
    测试能单独看见它。
    """
    assert _SWITCH in _gate_string_literals(_ROOT / "tests" / "conftest.py"), (
        f"tests/conftest.py 的 pytest_runtest_setup 没有读 {_SWITCH}"
    )


def test_zero_collected_still_fails_loudly() -> None:
    """本票不许破坏的既有语义之一:marker 收集到 0 条时 job 必须红。

    机制在**收集期**:`-m baseline_data` 匹配不到任何用例时 pytest 退 5,job 随之失败 ——
    这正是「有人把 baseline 测试挪出 test_cli.py」的防线(#637 复审确认过)。strict 开关
    改的是收集之后的 setup 行为,两者不相干;而任何吞掉退出码的写法(`|| true`、
    `continue-on-error`)会同时把两道闸一起关掉,所以一起钉住。
    """
    doc = _workflow_doc()
    job = _job(doc)
    step = _pytest_step(job)
    run = str(step["run"])

    assert "-m baseline_data" in run, "丢了 marker 过滤,job 就不再是 baseline 专用闸"
    assert "tests/cli/test_cli.py" in run, (
        "collect 范围必须钉在那个文件:lean job 只装 dev/backtest/nautilus,全树收集会 ImportError"
    )
    assert "||" not in run, f"`||` 会吞掉 pytest 的退出码(含 exit 5):{run!r}"
    assert step.get("continue-on-error") is not True
    assert job.get("continue-on-error") is not True


def test_a_missing_secret_still_no_ops_green() -> None:
    """既有语义之二:没有 secret 的 fork/PR 两边都照旧 skip(green no-op)。

    strict 开关只在**跑起来**之后才有意义。没 key 时那一步根本不执行(`steps.key` 的
    have 守卫),所以本票不会把「没配 secret」变成红 —— 票面 AC 的「无 key 两边都 skip」
    正是靠这个守卫成立的。
    """
    doc = _workflow_doc()
    job = _job(doc)
    steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]

    key_step = [s for s in steps if s.get("id") == "key"]
    assert key_step, "少了探测 secret 的那一步"
    assert "EODHD_API_KEY" in (key_step[0].get("env") or {})
    assert str(_pytest_step(job).get("if") or "") == "steps.key.outputs.have == 'true'"


def test_the_detector_rings_on_a_workflow_without_the_switch_positive_control() -> None:
    """阳性对照:给它一个**已知缺陷**的 workflow(就是本票修之前的形状),它响不响?

    没有这一条,上面那条主张转绿可能只是因为 `_effective_env` 恒返回一个含开关的字典 ——
    那样探针从来没有能力答错(qs-ge8a 的教训)。
    """
    doc = _workflow_doc()
    job = _job(doc)
    stripped = {k: v for k, v in (_pytest_step(job).get("env") or {}).items() if k != _SWITCH}
    without = {"env": doc.get("env"), "jobs": {_JOB: dict(job, env=None)}}
    step_env = _effective_env(without, without["jobs"][_JOB], {"env": stripped})

    assert _SWITCH not in step_env


@pytest.mark.parametrize("scope", ["workflow", "job", "step"])
def test_the_detector_sees_the_switch_at_every_scope_positive_control(scope: str) -> None:
    """阳性对照:三层 env 都算数 —— 检测器不是只认真实文件那一层。

    把开关从 job 挪到 step(或反之)对被测行为等价;只认一层的检测器会对一次正确的改法
    报红,而一道会假红的闸迟早被人关掉。
    """
    layers: dict[str, dict[str, Any]] = {
        "workflow": {},
        "job": {},
        "step": {"run": "uv run pytest -m baseline_data"},
    }
    layers[scope]["env"] = {_SWITCH: "1"}

    env = _effective_env(layers["workflow"], layers["job"], layers["step"])

    assert env.get(_SWITCH) == "1"


def test_the_gate_reader_lookup_can_fail_positive_control(tmp_path: Path) -> None:
    """阳性对照:同名一致性那条检查会因为「闸没读它」而失败,而不是只要文件里出现过就绿。

    刻意把开关名放进 **docstring** —— 全文 grep 会放行,AST 只看函数体里的字面量,
    于是这里必须报缺失。
    """
    fake = tmp_path / "conftest.py"
    fake.write_text(
        f'def pytest_runtest_setup(item: object) -> None:\n    """提到 {_SWITCH} 但没读它。"""\n'
        "    return None\n",
        encoding="utf-8",
    )

    assert _SWITCH not in _gate_string_literals(fake)


def test_the_strict_branch_itself_is_covered_elsewhere_positive_control() -> None:
    """阳性对照:本文件断言的那一行 env 之所以有意义,是因为读取端已被两处覆盖 —— 引用,不复制。

    这两条测试就是「strict ⇒ auth 失败照旧炸」的可执行证据。删掉或改名它们,本票补的
    workflow 那一行就退化成一个没人验证过的环境变量,所以这里把它们钉住。
    """
    wm55 = importlib.import_module("tests.probes.test_qs_wm55")
    e1nu19 = importlib.import_module("tests.probes.test_qs_e1nu_19")

    assert callable(getattr(wm55, "test_the_ci_canary_opts_out_of_the_courtesy", None)), (
        "conftest 侧的 strict 对照测试不见了(qs-wm55 / #637)"
    )
    assert callable(
        getattr(e1nu19, "test_the_ci_canary_opts_out_of_the_courtesy_positive_control", None)
    ), "replay 金样侧的 strict 对照测试不见了(qs-e1nu.19 / #642)"
    # 票面 AC 把「CI 红」和「消息已脱敏」写在同一句里,而这一行 env 正是让那条原始异常
    # 头一次进到 CI 日志的东西:401 的 HTTPError 消息带着完整 URL,URL 带着 api_token。
    assert callable(getattr(wm55, "test_a_rejected_key_never_reaches_the_error_text", None)), (
        "凭据脱敏的对照测试不见了 —— strict 会把原始异常送进 CI 日志(qs-wm55 / #637)"
    )
