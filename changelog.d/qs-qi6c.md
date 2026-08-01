## 2026-08-01 · IB 实盘武装闸移到构造入口:守卫从「可选」变「结构性」(qs-qi6c,#625)

- **修复**:`require_live_armed_venue` 现在在 `build_ib_node_config` **入口**执行,条件仅为
  `trading_mode == "live"`,**与 `dockerized` 无关**。此前它位于 `build_ib_gateway_config` 内,
  而后者只在 `dockerized=True` 时构造 —— 三处默认值都是 `False`(本模块刻意跑自己的容器),
  于是**门是真的、却装在一条默认不走的岔路上**。
- **复现(修复前,未武装、磁盘无 attestation)**:
  `build_ib_node_config(trading_mode="live", orders_enabled=True)` 成功构造出连
  **4001 实盘端口**、允许下单的执行客户端。修复后抛 `LiveArmingError`。
- **只读也拦**:只读会话同样连实盘账户,而下一次改动只需把 `orders_enabled` 翻成 True ——
  fail-closed 不就「这次不下单」讨价还价。
- **测试此前测错了函数**:五个既有调用点全部指向 `build_ib_gateway_config`,
  它们证明的是「没人走的那扇门是锁着的」。新增五条测试钉住**所有实盘路径必经的构造点**,
  其中一条专门钉住**成因**(守卫不得只在 `dockerized=True` 时生效)。
- **文档从负债变回资产**:模块 docstring 此前断言 IB 走了这道门 —— 那是假的。
  现在它成立了,并且**点名了调用位置**,让读者能去核对而不是只能相信。

精确定级:这是 **API 层的潜在 fail-open,不是当时活着的实盘通路**
(`trading_mode` 默认 `"paper"`,唯一生产调用方不传它)。但 fail-closed 的全部意义
就是下一个调用方绕不过去。
