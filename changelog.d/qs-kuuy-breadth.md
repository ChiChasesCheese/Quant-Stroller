## 2026-07-30 · 宽度轴:枚举交易所代码 + 三块横截面动量 (qs-kuuy,#610)

- **新增**:`quant.data.raw.raw_exchange_codes(exchange)` —— `raw_has_exchange` 答「这个交易所在不在」,
  缺一个答「**有哪些序列**」的兄弟。它读目录而非符号清单,因为 `raw/eodhd/symbol_lists` **只覆盖
  `US`** —— INDX / GBOND 研究没有 manifest 可读,而枚举篮子正是一个横截面研究**声明宇宙之前必须做的
  第一步**。放在 data 层是因为 glob raw 区是数据层特权(`tests/data/test_layer_discipline.py` 禁止
  research 代码碰那些路径)。宽度实验的首版从符号清单枚举 INDX,**静默得到两个空 block** —— 这就是
  它存在的理由。

- **新增**:`research/deep_breadth_xs_momentum_e2e.py` —— 补上此前漏掉的**宽度轴**。
  `deep_country_xs_momentum_e2e.py` 只用 **11 个名字**(每腿约 4 个),落在 Sharpe 0.287 / 门槛 0.297,
  差 0.01;它探了信号轴(时序 vs 横截面)却没探宽度,而 Grinold 基本法则说宽度不是细节
  (`IR ≈ IC·√N`)。raw 区其实有 **244 条 ≥30 年**的 INDX 序列,其中三块是本仓从未测过的正典横截面:
  **18 个 BCOM 单品种商品**(Erb-Harvey / Miffre-Rallis 宇宙,文献效应量 0.5–0.9,三块里最高)、
  **9 个 SP500 GICS 行业**、**9 个国别股指**。按 Asness-Moskowitz-Pedersen 的做法**块内排序、块间等
  风险合并**(把天然气收益和标普行业收益放进同一个排名是另一个、且动机更差的赌注)。

- **变更**:一次预注册、零参数搜索,**仍保守记在已有 family `xs_momentum` 名下并付满历史账** ——
  看到近失之后再放宽宇宙**本身就是搜索**,所以它是第 13 次 trial 而不是第 1 次。门槛按 playbook
  §6c **先算再跑**:13 trials × 33–35 年 = **0.57–0.58**(若 OOS 短于面板则 0.60–0.65),与文献
  0.5–0.9 有重叠,所以值得**恰好一枪**。披露的杂质:`BCOMPR` 是贵金属小合成而非单品种,机械正则会
  捞进来,留着不改规则,代价是多一个与 `BCOMGO` 相关的名字。
