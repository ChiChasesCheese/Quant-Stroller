## 2026-08-09 · 探针闸自身硬化:点号 id 映射 + 哑探针形状检测(qs-e1nu.22,#652)

ADR-0012 的探针闸守着每一张缺陷票,但没有人守着它。qs-e1nu.19(PR #642)的实测暴露两条洞,
共同点是**闸看起来是绿的,而它守的东西已经不在了**。两条都按 ADR-0012 探针先行:
先提交红版(7 条 strict xfail 全红 + 3 条阳性对照绿),再修,主张转绿后摘除 xfail 成为回归守卫。

- **`probe_path` 装不下带点号的票 id。** 它只把 `-` 换 `_`,于是 `qs-e1nu.19` 映射到
  `test_qs_e1nu.19.py` —— pytest 默认 import 模式拿 basename 去 `import_module`,点号是**包分隔符**,
  它会被读成「包 `test_qs_e1nu` 下的模块 `19`」,实测 `ModuleNotFoundError`。今天无害(闸只门
  `bug` 型票,而带点号的 id 目前都是 `task`),但它是定时哑弹:出现一张带点号的**缺陷**票时,
  闸会一边报 `missing`、一边要求一个装不进 pytest 的文件名,唯一的出路是绕过闸。
  现在标识符以外的字符**一律**归一成 `_`,与人手先例 `tests/probes/test_qs_e1nu_19.py` 一致 ——
  方向是**让代码追上先例**,`audit_probes` 的 `missing` 判定随之认得已存在的下划线命名。
- **`Skipped` 逃逸让探针静默变哑。** `strict=True` 的 xfail 只裁决红(吸收)与绿(XPASS,逼你收尾),
  **`skipped` 是它唯一不管的那一种** —— 一条会把自己变成 skip 的探针在 CI 上永远是一行安静的绿,
  和「查过了、没问题」长得一模一样(qs-ge8a 的失败模式换了身衣服)。而 `Skipped` 继承
  `BaseException` 不是 `Exception`,`pytest.raises` 拦不住它。新增两道**分工刻意**的检查:
  - `quant.probes.probe_shape`(公开,gap kind `silent-skip`)—— AST 判据,抓探针文件**自己写得出来**
    的形状:`except BaseException` / 裸 `except`(探针的裁决本身走 `BaseException`:`Skipped` 与
    `pytest.fail()` 的 `Failed` 都不是 `Exception` 子类)、`pytest.skip()` / `importorskip()`
    (模块级那种最狠:整个文件一次性消失,而 AST 上它仍是形状完美的探针)、压在主张上的
    `mark.skip(if)`(skip 先于 xfail 结算,主张根本不被裁决)。
  - `tests/probes/conftest.py` 的**结局守卫** —— 任何探针把自己报成 `skipped` 就地变失败
    (xfail 的那种除外)。这一半补上 AST 的盲区:`Skipped` 由被调用的**生产代码**抛出、
    穿过 `pytest.raises` 逃出探针体,正是 qs-e1nu.19 实测的那一种,静态不可见。
    **刻意没有豁免开关** —— 一个「这条可以 skip」的标记会立刻变成下一条哑探针的藏身处。

**验证**:`tests/probes` + `tests/architecture` 262 passed / 15 xfailed / **0 skipped**;
既有 15 条 xfail 探针一条未动(证明结局守卫分得清 xfail 与真 skip);全量 18 个探针文件零误报,
其中把仓里**最纠缠 skip 的真探针**(`test_qs_e1nu_19.py`:就地翻译 + 四处
`pytest.raises(pytest.skip.Exception)`)当假阳性对照钉住 —— 这道闸的第一个受害者绝不能是
仓里唯一一份写对了的先例。`uv run python -m quant.probes` 仍退出 0。

判据的边界写在 `probe_shape` 的 docstring 和 `tests/probes/README.md` 的经验区里:
**文件里写得出来的形状归 AST,跑出来才知道的归结局。**
