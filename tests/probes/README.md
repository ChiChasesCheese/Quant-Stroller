# tests/probes — 缺陷主张的可执行形式

> **一条没有可执行探针的缺陷主张是假设,不是发现。**(ADR-0012)

依据是实测:一次架构评审的 8 条主张里 **3 条被证伪、2 条被修正**。每一条被证伪的主张都离一次
廉价的证伪检查只差一步 —— 失败模式不是判断力,而是**在跑那一步之前就先报了**。

## 怎么写一个探针

文件名 `test_<票号,非标识符字符一律换下划线>.py`(`qs-e1nu.19` → `test_qs_e1nu_19.py`;
理由见下面的坑一),里面**两样都要有**:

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

## 两条踩过的坑(qs-e1nu.22,来自 qs-e1nu.19 的实测)

两条都是**闸自己**的洞,共同点是:闸看起来是绿的,而它守的东西已经不在了。

### 坑一 · 文件名就是模块名

pytest 默认 import 模式拿 basename 去 `import_module`,**点号在模块名里是包分隔符**:
`test_qs_e1nu.19` 会被读成「包 `test_qs_e1nu` 下的模块 `19`」,实测 `ModuleNotFoundError`。
`probe_path` 从此把标识符以外的字符**一律**归一成 `_`(此前只归一 `-`)。
写探针时照做就行 —— 带点号的子票 id(`qs-xxxx.n`)是 bd 的常态。

### 坑二 · `Skipped` 逃逸会让探针静默变哑

**`strict=True` 的 xfail 只裁决两种结局:红(吸收)和绿(XPASS,逼你收尾)。
`skipped` 是它唯一不管的那一种。** 一条会把自己变成 skip 的探针,在 CI 上永远是一行安静的绿,
和「查过了、没问题」长得一模一样 —— 这正是 qs-ge8a 那个「从来没有能力答对的探测器」换了身衣服。

而 `Skipped` 继承的是 **`BaseException` 不是 `Exception`**,所以 `pytest.raises(SomeError)`
**拦不住它**。qs-e1nu.19 的探针体里就是这个形状:被测的 fixture 会把「没 key」翻译成 skip,
它穿过 `pytest.raises` 直接逃出探针。正确的写法是**就地把它翻译成一次失败**
(`tests/probes/test_qs_e1nu_19.py:141-148`):

```python
try:
    with pytest.raises(RawUnavailableError):
        _fixture_body()()
except pytest.skip.Exception as exc:          # 点名要拦的异常,不要裸捕 BaseException
    pytest.fail(f"非 auth 的失败被吞成了 skip:{exc}")
```

现在有两道机器闸兜着,**分工是刻意的**:

| 闸 | 位置 | 抓什么 | 抓不到什么 |
|---|---|---|---|
| AST 形状 | `quant.probes.probe_shape` → gap kind `silent-skip` | 探针文件**自己写得出来**的形状:`except BaseException` / 裸 `except`、`pytest.skip()` / `importorskip()`(尤其模块级)、压在主张上的 `mark.skip(if)` | 生产代码抛出的 `Skipped` |
| 结局守卫 | `tests/probes/conftest.py` | 任何探针把自己报成 `skipped`(xfail 的那种除外) | 收集期就炸掉的文件 |

**文件里写得出来的形状归 AST,跑出来才知道的归结局。** 结局守卫刻意**没有**豁免开关:
一个「这条可以 skip」的标记会立刻变成下一条哑探针的藏身处。环境真的供给不上,
说明这条主张还不是可执行证据 —— 改成注入 / mock,不要在 CI 上换一行安静的绿。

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
uv run python -m quant.probes          # 退出码 1 = 有缺陷主张没有探针(或探针形状不对)
uv run pytest tests/architecture/test_every_bug_claim_has_a_probe.py   # 闸自己的正反用例
uv run pytest tests/probes             # 结局守卫在这里生效
```

## 反方向:票关了,探针还红着(qs-1kwa)

上面整页说的都是**开票**方向。闭环还有另一条腿,而它**不会自己响**:
`xfail(strict=True)` 在缺陷仍在时是**通过**的,所以「票已关闭 + 探针仍 XFAIL」在 CI 上
就是一行安静的绿。`qs-zadr` 凭一个躺在未合并分支上的 commit 被关掉,这个矛盾躺了 7 天。

`quant.probes` 现在两个方向都门:

| 方向 | 判据 | gap kind |
|---|---|---|
| 立票 | open 的 bug 票必须有形状正确的探针 | `missing` / `no-claim` / `no-control` / `silent-skip` |
| 关票 | closed 的 bug 票,探针不许仍有 `xfail(strict=True)` | `closed-still-red` |

**收尾顺序因此是有约束的**,两道闸从两侧夹住它:先摘标记再关票,`no-claim` 会红
(探针什么都不断言了,而票还开着);先关票再摘标记,`closed-still-red` 会红。
正确的做法是**同一次推送里做完**:修好 ⇒ XPASS ⇒ 摘 `xfail` 标记 ⇒ 关票 ⇒
`scripts/refresh_ticket_mirror.sh` 刷镜像(CI 读的是镜像,本地读的是 live `bd`)。

### 故意留着的红要**具名声明**

有些红是设计上的强制函数(例:一条主张留作某次迁移的强制收尾)。允许,但必须写出来:

```python
@pytest.mark.xfail(strict=True, reason="STANDING-RED qs-xxxx: 留作 pod 迁移的强制收尾")
```

写在注释里不算数 —— 判据只读 `reason` 实参。于是「故意」变成 `rg "STANDING-RED" tests/probes`
搜得到、可审计的声明,而不是靠人记得。

存量(清点当日 9 张 closed 票的探针仍红)在 `quant.probes.LEGACY_CLOSED_STILL_RED`,
每条带一句逐张读关票理由后写下的分类,**只能变短**。清一条的正确做法是二选一:修好缺陷,
或者把票重开。**把一张假关票改标 `STANDING-RED` 来消红是不允许的。**
