## 2026-07-28 · 复权缝落地:panel_view 聚合后处理 + ex-date 窗口豁免 + 面板级基准一致性闸(qs-spuj)

- **新增(§2.2 scale 查表)**:`quant.data.raw.raw_adjustment_scale(exchange, code, ...)`——
  按 (code, 交易日) 查表返回 `adjusted_close/close` 这一个乘子,复用 `raw_bars` 内部已经在
  算的同一行公式(抽成 `_vendor_adjustment_scale`/`_eod_path` 共享 helper,不新写第二套推
  导);`quant.data.panel.eodhd_adjustment_scale(symbols, ...)` 把它桥接成
  `panel_view(..., adjustment_scale=...)` 需要的 `Symbol -> Series` 形状。qs-v1nr(#584)已经
  把 `adjustment_scale` 参数位、以及"复用 `_rescale_prices` 应用同一乘子"这一步接好——本票
  只补上那个参数的**查表来源**(qs-v1nr 测试注释原话:"deriving a real vendor scale from
  raw.py is qs-spuj's job")。端到端测试(`tests/data/test_panel_view_adjustment_scale.py`):
  合成一个真实跨越 2:1 拆股的 fixture,`panel_view(as-traded bars, adjustment_scale=查表结果)`
  与 `panel_view(vendor 已复权 daily bars)` 逐位相同(`check_exact=True`)。
- **新增(§2.3 ex-date 窗口豁免)**:`quant.data.raw.raw_ex_dates`(splits+dividends 并集)、
  `ex_date_free_window(codes, start, end, ...)` → `dict[str, ExDateWindowCheck]`——在**窗口选
  择时**显式判定某个 (code, 窗口) 是否含已知 ex-date,不是运行时静默跳过;供 qs-uou4 的 CI
  矩阵直接复用（`ExDateWindowCheck.eligible` + 具名的 `ex_dates`，便于写
  `_KNOWN_CADENCE_EXEMPTIONS[...] = "理由字符串"` + `xfail(strict=True)`）。正反测试见
  `tests/data/test_ex_date_window.py`（含窗口边界闭合的回归钉）。
- **新增(§2.4 基准一致性闸,不可豁免)**:`quant.data.quality._check_panel_field_basis_
  consistency` 把 qs-3qyx 交付的单标的 `ohlc_basis_consistency`(`audit_bars`)按列复用、推
  广到面板形状(`Mapping[str, DataFrame]`),接入 `audit_panels` 的检查电池,`panel_field_
  basis_consistency` 为 FAIL 级、无条件跑(不受 broad-universe 分支影响)。坏 fixture(开盘
  raw 基准 vs 收盘复权基准不一致,SPY/QQQ/IWM/DIA 幽灵股息同款)必 FAIL + `raise_if_failed()`
  必抛;好 fixture 必 OK。cadence 不变性比较前置调用 `audit_panels(...).raise_if_failed()`
  即可拿到这道闸——端到端测试里也这样示范用法。
- **验证**:`uv run pytest tests/data -q`(825 passed / 9 skipped，跳过项均为既有
  `--extra options`/composite-adapter 原因，与本票无关）+ ruff + ruff format + `mypy
  src/quant/data/{raw,panel,quality}.py`(全量 `mypy src` 里另有 24 个 `src/quant/web/**`
  的 `untyped-decorator` 报错，与本票文件无关，环境未装 `--extra web` 时的既有底噪）+
  `lint-imports`（8 kept / 0 broken）全绿。
