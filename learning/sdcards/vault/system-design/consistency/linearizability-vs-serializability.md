---
tags: [sd/consistency]
source: https://jepsen.io/consistency
outline: system-design.consistency.consistency-models
---

线性一致性 (linearizability) 和可串行化 (serializability) 分别约束什么？各属于哪个领域？

---

- **线性一致性**：单对象、带实时性约束——一次写完成后，任何后续读必须看到它。属于分布式复制/共识的正确性性质。
- **可串行化**：多对象、事务隔离级别——并发事务的结果等价于某个串行执行顺序，**不**要求实时性。
- 两者正交，同时满足 = **strict serializability**（如 Spanner）。
