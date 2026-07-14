# cn_pead_neutral — 什么产生了这份三件套(诚实标注)

**这份轨迹的核心价值是「拼接 seam + CN 时钟前推」基础设施验证,不是策略业绩。**

## 产生参数(fornax `research/cn_papertrack_extend.py`,2026-07-14)
- 数据面:**AkShare 增量拼接 jqdata 骨架**(`SplicedCnSource` 单一 seam)。jqdata 冻结 `2026-06-26`
  → AkShare hfq 增量前推到 `2026-07-14`,**+12 OOS 交易日**(拼接边界日收益 = AkShare 真实收益,
  实测 `0.000973` 无跳空)。这是本 PR 要验证的东西,已验证。
- 宇宙:**`hs300` 的前 120 名子集**(`--max-codes 120`),**不是** #245 的 `hs300+zz500` 全形态。
- 信号:**业绩预告 guidance**(`fin_forecast` 的 `profit_ratio` 中值,PIT 按 `pub_date`),
  **不是** #245 的实报 SUE(`indicator.inc_net_profit_year_on_year` 标准化)。
- 对冲腿:合成等权 `INDEX` 列做空 `-1`(见 `target_*.csv` 末行 `INDEX,-1.0`),多头篮子和 `+1`
  —— 构造上是市场中性,但对冲是**粗糙的等权合成指数**、**无 `vol_target` 降杠杆**(#245 有)。

## 为什么 Sharpe −0.21 / MaxDD −73.78%,和 #245 的 0.366 / −36.3% 差很远
**不是同一个东西,不能对比。** 逐年看:2014 −32.7% / 2015 −18% / 2019 −29.2% —— 2014-15 蓝筹
牛熊里,做空宽基指数 + 多 22 只低码深市小票,**风格/beta 严重错配**(小票在蓝筹行情里跑输被做空
的指数),粗糙合成指数对冲 + 无降杠杆放大了回撤。这是**子集 + 粗对冲 + 无 vol-target 的伪影**,
是诚实的研究现象,不是 seam 的 bug,更**不是 #245 市场中性 sleeve 崩了**(那个冻结在 0.366)。

## reconcile 才是 paper-track 这一层的真活,它很好
`correlation 0.979 / tracking_error 0.037 / sharpe_decay 0.066 / hit_rate 0.998` —— 实盘执行路径
(`LiveEngine`)和向量纸面孪生几乎逐点吻合,**执行漂移 ≈ 0**。paper-track 验证的是执行保真,不是
重新证 alpha;这一层通过。

## 要跑「真·可部署形态」怎么办
全形态 = `--universe hs300+zz500`(去掉 `--max-codes`)+ 在 book 构造里挂 `vol_target` 降杠杆
(de-lever only)+ 用实报 SUE 而非 guidance。fornax 周度入口本身已幂等,换参重跑即覆盖本三件套。
