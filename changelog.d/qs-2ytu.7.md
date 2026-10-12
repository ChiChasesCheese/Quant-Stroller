## 2026-10-12 · 长历史 carry 输入入 raw:FRED DTB3 / French 国别分红 / Shiller S&P D/P(qs-2ytu.7,#738)

- **新增**:`quant.data.raw_carry` —— 三个新 raw vendor 分区(`raw/fred/`、`raw/french/`、`raw/shiller/`,
  由 `scripts/carry_raw_archive.py` 原样归档、只进不改、`manifest.jsonl` 记 sha256)。
  `dtb3_short_rate` 默认把 DTB3 的**贴现**收益率换成与 UST3M 同口径的债券等价收益率(1990–2026 重叠段
  实测 `UST3M − BEY(DTB3)` = −1.4bp,而 `UST3M − DTB3` = +5.5bp 且随利率水平增大);
  `french_country_dividend_credit` = French 本币国别市场组合「含息 − 不含息」月度收益;
  `shiller_dividend_yield` = S&P Composite `D / P`。离线全 NaN,不插补(#738)。
- **新增**:`LegSpec.history` + `indx_carry_convention(history=True)` —— 只在主来源未测到的日子按声明顺序
  补(GSPC←Shiller;N225←French Japan;HSI←`INDX/HSIDV`(恒指全收益)→French HK;AORD←French
  Australia;AEX←French Netherlands),**绝不覆盖**已测值,source 里写明各补了多少。`history=False`
  即 qs-kuuy.9 口径,不变(#738)。
