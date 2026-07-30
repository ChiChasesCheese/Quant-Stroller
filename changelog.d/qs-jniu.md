### 修复 · Deflated Sharpe 闸门在非日频下失去校准(qs-jniu)

`probabilistic_sharpe_ratio` 建立在**每根 bar 的** Sharpe 上,却把年化输入用硬编码 `√252`
反年化;而 `deflated_sharpe_gate` 是按 market 日历年化的(`crypto 365` / `A股 242` /
`1min ≈ 98280`)。两个日历不一致时整个 `z` 统计量被 `√(ppy/252)` 重缩放,闸门不是变松也不是
变紧——**是失去校准**:

| cadence | `sr = 1.1×bench` 时报告的 prob | 正确值 |
| --- | --- | --- |
| daily | 0.5625 | 0.5625 |
| 5min | 0.9175 | 0.5626 |
| 1min | **0.9990** | 0.5626 |

也就是说分钟频下 DSR 退化成「Sharpe 是否比 benchmark 高一点点」,多重检验 haircut 实质失效
——一个只会输出 0 或 1 的闸门没有判别力。`breakeven_sharpe` 更是在**同一个函数内部**自相
矛盾:用 `periods_per_year` 计算 `trials_sr_std`,却调用硬编码 252 的 PSR 打分,于是它返回的
「刚好过闸的 Sharpe」实际过不了闸。

修法是把 `periods_per_year` 贯穿 `probabilistic_sharpe_ratio` /
`minimum_track_record_length` / `breakeven_sharpe` / `max_trials` / `honesty_report` 与闸门
本身,默认仍是 252。

**历史判决零位移**,已逐行核对而非声称:`us.stock`/`fx.spot` 本来就是 252(硬编码假设的正是
这个值),`cn.stock` 242 与 `crypto.spot` 365 的方向是**收紧**,且 384 行里无一行跨越 0.95
阈值 —— PASS→REJECT 与 REJECT→PASS 均为 0。

顺带补上一个可审计性缺口:ledger 现在记录 `periods_per_year`。这次修正必须靠 `market` 列反
推每行用了哪个日历,而 31 个 PASS 里有 25 行(旧 schema 的 overlay 路径)既无 market 又无
`dsr_prob`,永久不可审计;其中 4 行是非 252 日历的 overlay(`top_cn_issuance` ×2、
`top_funding_saturation` ×2),需要重判。
