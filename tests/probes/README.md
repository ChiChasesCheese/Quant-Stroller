# tests/probes — 缺陷主张的可执行形式

> **一条没有可执行探针的缺陷主张是假设,不是发现。**(ADR-0012)

依据是实测:一次架构评审的 8 条主张里 **3 条被证伪、2 条被修正**。每一条被证伪的主张都离一次
廉价的证伪检查只差一步 —— 失败模式不是判断力,而是**在跑那一步之前就先报了**。

## 怎么写一个探针

文件名 `test_<票号,横杠换下划线>.py`,里面**两样都要有**:

```python
import pytest

@pytest.mark.xfail(strict=True, reason="qs-xxxx: 一句话说清缺陷")
def test_<缺陷不再存在的断言>() -> None:
    ...          # 缺陷还在 -> 红 -> xfail 吸收;缺陷修好 -> 绿 -> XPASS -> CI 红,逼你收尾

def test_<检测逻辑真的会响>_positive_control() -> None:
    ...          # 构造一个**必须**触发的情形
```

## 为什么是 strict xfail

它让三件事同时成立,而且不需要任何人记得去做:

| 时刻 | 行为 |
|---|---|
| 立票时 | 探针红 → xfail 吸收 → CI 绿,但**主张已被记录且可复跑** |
| 修好时 | 探针绿 → **XPASS → CI 红** → 强制回来删标记、关票 |
| 伪造缺陷 | 立刻 XPASS → 写不出红探针就证明不了缺陷存在 |

**探针因此同时是主张、验收判据、和永久的回归守卫。**

## 阳性对照不是形式主义

qs-ge8a(已撤回)用 `max(date)` 检验幸存者偏差,而档案是**按完整日历填充**的 —— 那个探针
**从来没有能力答对**,但它看起来完全正常。阳性对照就是问一句:**给它一个已知的缺陷,它响不响?**

## 边界

- **只门 `bug` 类票。** task/feature 说的是「应该有 X」,不是「X 是坏的」——
  对它们要探针会让这道闸对所有在建工作常亮,而一道常亮的闸等于没有闸。
- **不覆盖 refactor。** 「行为不变」的可执行形式是 characterization test,形状不同,
  而且无法从 diff 可靠判断一次改动是不是 refactor。
- 存量走 `quant.probes.LEGACY_UNPROBED_BUGS`,**只能变短** —— 一条已有探针却留在白名单里的票
  会被闸自己报出来。

## 修好一条之后

1. 探针 **XPASS** ⇒ CI 红(strict xfail 的本意);
2. 摘掉 `xfail` 标记,让它转为**永久回归守卫**(探针不随票关闭而删除);
3. `bd close <票号>`;
4. **同一个 PR 里刷新票据镜像**:`bash scripts/refresh_ticket_mirror.sh`。

第 4 步不是可选的。本地闸读 live `bd`,**CI 读已提交的镜像** —— 只做前三步会让 CI 报
`no-claim`:镜像里那张票还开着,而探针已经没有主张了。这个顺序在 qs-q3dn 上真实踩过一次。

## 跑

```bash
uv run python -m quant.probes          # 退出码 1 = 有缺陷主张没有探针
uv run pytest tests/architecture/test_every_bug_claim_has_a_probe.py
```
