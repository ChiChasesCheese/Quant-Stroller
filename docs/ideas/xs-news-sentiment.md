# XS 新闻情绪极端 + 反向（美股）

## 这是什么（一句话）

用 PIT 新闻情绪面板做横截面多空：在情绪极端档做反向（或对照做顺势），看能否过研究闸。

## 背后的知识点

- **横截面（XS）**：同一天在股票之间排序，做多一端、做空另一端，而不是押单票时序。
- **新闻情绪**：对标题/正文打分得到 `sentiment_norm`；`sentiment_count` 衡量当日注意力厚度。
- **反向 vs 动量**：反向赌「过度反应会均值回归」；动量赌「情绪会自我实现」。必须预注册对照臂，不能事后只报好看的方向。
- **PIT**：只用当时可得的情绪归档，禁止用「今日名单」回填历史。

## 为什么它可能有效？谁在另一边亏钱？

故事是散户/短线资金对突发新闻过度反应，情绪尖峰后价格回撤。另一边亏钱的是「追新闻头条」的拥挤单。若市场已把情绪因子套利干净，或噪声盖过信号，故事就不兑现。

## 怎么变成信号？

`SentimentProvider` → 日频 `sentiment_norm` / `sentiment_count` 面板；预注册 8 格（分位宽、持有期、z 阈值、注意力门控、符号对照、Δ 情绪）。经 `run_experiment`；研究全 REJECT 则跳过 `book_e2e`。

## 有什么坑？

- 情绪覆盖与刷新窗（qs-554v）会改变样本；本轮用当时已物化的 ~501 名归档。
- `n_trials=8` 进 DSR；扫格后「最好一格」不能当单次试验读。
- 与逃顶线的「新闻弹性」不同：本 family 是 **XS 选股**，不是 book 降仓 overlay。

## 我们实测的结果

票 **qs-b4b**；family `qs_b4b_news_sentiment`；窗 2016-01→2026-07（501 名）。**8/8 REJECT**；执行闸未开（研究未过）。

| 配置 | OOS Sharpe | 判决 |
|---|---|---|
| xs_attn_rev_f20_h5（最好） | **+0.479** | REJECT（< 0.5 目标；DSR fail） |
| xs_tail_rev_f20_h5 | +0.423 | REJECT |
| xs_z20_rev_f20_h5 | +0.267 | REJECT |
| xs_tail_rev_f10_h5 / h21 | +0.228 | REJECT |
| xs_delta_rev_f20_h5 | −0.622 | REJECT |
| xs_z15_rev_f20_h5 | −0.720 | REJECT |
| xs_tail_mom_f20_h5（顺势对照） | −0.742 | REJECT |

诚实读法：反向臂略优于顺势对照，但最好一格仍过不了净 Sharpe / DSR 闸——情绪极端反向在本数据与成本下**不可部署**。刷新归档（qs-554v）若重跑，应开新票并重新付 `n_trials`，勿翻案本 ledger。

收据：`research/xs_news_sentiment_e2e.py`、`research/xs_news_sentiment_e2e.json`；ledger `qs_b4b_*` 行(canonical `$QUANT_LEDGER`,仓库镜像 `research/ledger_snapshot.parquet`)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [市场情绪因子](../concepts/market-sentiment-factors.md) |
| 同域 | [逃顶（注意力/新闻弹性 overlay）](bull-top-detection.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 下游 | [研究总账](../research-log.md) |
