# 策略栈维度进单一 ledger,字段名叫 stack 而非 layer

2026-07-07 记分板混层事故(macro vol-target overlay 的 PASS 与横截面 alpha 同榜,被读成
"6 个 alpha 通过",实为 2-3 个 overlay 的重复别名)暴露两层缺一个维度。我们决定:**不拆
两个 ledger**,而是在唯一 ledger 上加 `stack ∈ {alpha, overlay, book}` 维度——拆库会打碎
per-family 累计 DSR 记账(多重检验的跨轮记忆是框架的核心资产)且工具链翻倍;维度化保留
一份诚实总账,呈现层(scoreboard/CLI/报表)按 stack 分组。字段名取 `stack` 而非直觉的
`layer`,因为 "layer" 在本仓已是数据分层 L0/L1/L2 的 canonical 词(CI
`test_layer_discipline`、docs 数据分层页)——一词两义正是本次混淆的根。legacy 行按
family 名前缀回填(`infer_stack`),新实验可显式传 `stack=`。

## Consequences

- overlay 的 PASS 从此不再冒充 alpha,但它仍用 alpha 的闸(DSR vs 零)在测——overlay 该问
  的是"vs 裸 benchmark 的净增益",这是后续票(BACKLOG:overlay benchmark 闸)。
- family 命名卫生成为显性约定:一个方向一个名,别名会绕开 stack 回填与累计 N(见
  CONTEXT.md「family」)。
