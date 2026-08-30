# 3 · 算法的 28 定律与交易题型

> 一句话定位:coding 轮的分——把刷题压成 18 个模式,再吃透 order book 这一道题。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - LeetCode 的 3000 题在面试里只以 **18 个模式**出现;背题号没用,背「识别信号 → 骨架」才有用。
    - Quant dev 最高频的 coding 题是**手写 order book**,不是 DP。它一道题同时测数据结构选型、O(1) 增量维护、内存管理和领域理解。
    - order book 的评分点只有一句话:**top-of-book 必须 O(1),cancel 必须 O(1)**。做不到这两条,再漂亮的撮合逻辑也不给分。
    - 同价 FIFO 用 price level 内的 intrusive 双向链表 + `order_id → node` 哈希表;撤单不许遍历链表。
    - 流式统计(Welford / EWMA / 单调队列 / reservoir / Count-Min / HLL / t-digest)是 quant 面「送分但答不深」的一档,能说出**误差保证和空间界**才算答完。
    - 数值稳定性大厂几乎不问、quant 必问:价格用整数 tick、金额用 decimal、求和用 Kahan/Neumaier、方差用 Welford。
    - 概率题(Jane Street 一档)只有 10 个母题;记的是**一句话解法核心**,不是完整推导。
    - 「还能更快吗」永远有三个方向可答:**算法降阶 / 常数因子与 cache / 换问题定义**。答不出前两个至少答第三个。
    - 白板 45 分钟的时间分配是可以背的:澄清 5 / 朴素解 5 / 优化 5 / 写码 20 / 自测 7 / 测试策略 3。

---

## 3.1 模式压缩:18 个模式覆盖 90% 的 coding 轮

这张表是本章的核心资产。用法是**反向查**:读完题干,先在「识别信号」列找关键词,再照「骨架」写。

| # | 模式 | 识别信号(题面出现什么词) | 骨架一句话 | 经典题 | 复杂度 | 最常见错法 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 双指针(对撞) | 已排序数组、「两数之和」、回文、容器盛水 | 左右指针向中间收,每步排除一整侧 | Two Sum II、Container With Most Water | O(n) | 忘了「为什么可以排除一整侧」的单调性论证,面试官一追问就崩 |
| 2 | 双指针(快慢) | 链表环、找中点、原地删除 | 慢指针写、快指针读,或速度差 2:1 | Linked List Cycle II、Remove Duplicates | O(n)/O(1) 空间 | 环入口公式背错;`fast.next` 判空漏一层 |
| 3 | 滑动窗口 | 「连续子数组/子串」+「最长/最短/恰好 K」 | 右扩到不合法,左缩到合法,窗口内维护一个可增删的统计量 | Longest Substring Without Repeating、Minimum Window Substring | O(n) | 「恰好 K」直接写成一个窗口;正解是 `atMost(K) - atMost(K-1)` |
| 4 | 前缀和与差分 | 「区间和」、多次查询、区间整体 +x | 前缀和答查询,差分答更新,二维用容斥 | Subarray Sum Equals K、Range Addition | 预处理 O(n),查询 O(1) | 负数存在时还想用滑动窗口;正解是前缀和 + 哈希表 |
| 5 | 单调栈 | 「下一个更大/更小」、柱状图面积、每日温度 | 栈内保持单调,弹出时**当前元素就是被弹者的答案** | Daily Temperatures、Largest Rectangle in Histogram | O(n) | 边界哨兵没加,最后残留栈元素没处理 |
| 6 | 单调队列 | 「固定窗口内的最大/最小」 | 双端队列存下标,尾部弹掉不可能成为答案的,头部弹掉出窗的 | Sliding Window Maximum | O(n) | 存值不存下标 → 无法判断是否出窗 |
| 7 | 二分答案 | 「最小化最大值」「最大化最小值」「能否在 X 内完成」 | 对**答案**二分,写一个 `feasible(x)` 单调判定 | Koko Eating Bananas、Split Array Largest Sum | O(n log C) | 没证明 `feasible` 单调;左闭右开与闭区间混写导致死循环 |
| 8 | 堆与 top-K | 「第 K 大」「前 K 个」「合并 K 个有序」 | 求第 K 大用**大小为 K 的小顶堆**,不是排序 | Kth Largest Element、Merge k Sorted Lists | O(n log k) | 用大顶堆装全部 → O(n log n),白丢一个优化点 |
| 9 | 并查集 | 「连通分量」「账户合并」「冗余连接」 | `find` 路径压缩 + `union` 按秩合并 | Number of Provinces、Redundant Connection | 近 O(1) 均摊 | 只写路径压缩不写按秩,或反过来;两个都要才是 α(n) |
| 10 | 图 BFS/DFS | 网格、岛屿、最少步数、四联通 | 最少步数一律 BFS;可达性/计数用 DFS | Number of Islands、Rotting Oranges | O(V+E) | 用 DFS 求最短路;visited 在入队时标记而不是出队时(反了会重复入队) |
| 11 | 拓扑排序 | 「依赖」「先修课」「编译顺序」「检测环」 | 入度为 0 入队,出队时减邻居入度;出队数 < N 即有环 | Course Schedule I/II、Alien Dictionary | O(V+E) | 忘了「出队数 < N」这个环判据,另写一套 DFS 三色 |
| 12 | 最短路 | 带权、「最小成本」「最小努力」 | 非负权 Dijkstra + 堆;有负权 Bellman-Ford;全源 Floyd | Network Delay Time、Cheapest Flights K Stops | O(E log V) | 有负权还用 Dijkstra;K 步限制题用 Dijkstra 而不是分层 BFS/Bellman-Ford |
| 13 | 回溯剪枝 | 「所有排列/组合/子集」「N 皇后」「数独」 | 选择 → 递归 → 撤销;剪枝写在**进入分支之前** | Permutations、Combination Sum、N-Queens | 指数级 | 去重时没先排序、没写 `if i>start and a[i]==a[i-1]: continue`;结果集 append 时忘了拷贝 |
| 14 | 区间 DP | 「戳气球」「回文子串」「石子合并」 | 按**区间长度**从小到大枚举,`dp[i][j]` 由内层区间拼 | Burst Balloons、Longest Palindromic Subsequence | O(n³) 或 O(n²) | 循环顺序按 i 递增写 → 依赖的子区间还没算 |
| 15 | 背包 | 「容量/预算约束下最大价值」「凑金额」 | 01 背包容量**倒序**,完全背包**正序**;组合数外层物品、排列数外层容量 | Coin Change、Partition Equal Subset Sum | O(nW) | 一维数组循环方向搞反;组合/排列两种计数的循环嵌套顺序搞反 |
| 16 | 字符串匹配 | 「子串出现」「周期」「最短回文」 | KMP 的 next 数组 = 最长真前后缀;哈希用 Rabin-Karp 双模 | Implement strStr、Shortest Palindrome | O(n+m) | 单模数哈希被构造碰撞;KMP 的 next 定义(是否偏移 1)自己都没统一 |
| 17 | 位运算 | 「只出现一次」「子集枚举」「状态压缩」 | 异或消对;`x & (x-1)` 去最低位 1;`sub = (sub-1) & mask` 枚举子集 | Single Number I/II/III、Subsets | O(n) 或 O(3ⁿ) 子集枚举 | Python 里假设 32 位补码;C++ 里对有符号数左移(UB) |
| 18 | 扫描线 / 设计题 | 「区间合并」「会议室」「天际线」「设计 LRU」 | 事件按坐标排序,进出各一个事件,扫过去维护计数或堆 | Merge Intervals、The Skyline Problem、LRU Cache | O(n log n) | 同坐标事件的先后顺序没定义(先出后进还是先进后出)→ 边界差一个 |

分诊逻辑本身也能背下来。这张图回答:**读完题干第一句,往哪个方向走**。

```mermaid
flowchart TD
    Q["读完题干"] --> A{"输入是序列还是图"}
    A -->|"序列 / 数组 / 字符串"| B{"要的是子数组还是子序列"}
    A -->|"图 / 树 / 依赖关系"| G{"有权重吗"}
    B -->|"连续子数组"| C{"窗口固定长度吗"}
    B -->|"不连续子序列"| D["DP:先想状态定义再想转移"]
    C -->|"固定"| C1["单调队列 或 前缀和"]
    C -->|"不固定"| C2["滑动窗口:右扩左缩"]
    G -->|"无权"| G1["BFS 求最短 / DFS 求可达"]
    G -->|"有权非负"| G2["Dijkstra 加堆"]
    G -->|"有依赖顺序"| G3["拓扑排序"]
    Q --> E{"题面出现 最小化最大值"}
    E -->|"是"| E1["二分答案 加 feasible 判定"]
    Q --> F{"题面出现 下一个更大"}
    F -->|"是"| F1["单调栈"]
```

---

## 3.2 手写 order book:quant dev 最高频的一道 coding 题

这道题的地位相当于大厂的「设计 LRU」。区别是:LRU 只有一个正确答案,order book 有五个可辩护的选型,面试官要听的是**你为什么选这个**。

### 3.2.1 接口先定,再谈实现

```python
class OrderBook:
    def add_limit_order(self, order_id: int, side: str, price: int, qty: int) -> list[tuple]:
        """返回本次产生的成交列表。price 是整数 tick,不是 float。"""

    def cancel(self, order_id: int) -> bool:
        """O(1)。返回 False 表示已成交或不存在——不是异常。"""

    def best_bid(self) -> tuple[int, int] | None:  # (price, total_qty)
    def best_ask(self) -> tuple[int, int] | None:
```

四个签名里已经埋了三个评分点:

1. `price: int` —— 价格是**整数 tick**,不是 float。理由见 3.4 节。
2. `cancel` 返回 `bool` 而不是抛异常 —— 撤单撞上成交是**正常竞态**,不是错误路径。真实系统里这个语义写在状态机里:`src/quant/broker/order_state.py:22` 的 `_ALLOWED` 显式转移表规定了哪些状态还能撤。
3. `add_limit_order` 返回成交列表 —— 撮合是 add 的**副作用**,不是另一个公开方法。把 `match()` 暴露成公开接口的设计,会让调用方能在两次 add 之间观察到不一致的簿。

### 3.2.2 数据结构选型:五个候选的真实对比

| 结构 | add(新价位) | add(已有价位) | cancel | top-of-book | 按价遍历 | cache 行为 | 什么时候选它 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `std::map<price, Level>`(红黑树) | O(log n) | O(log n) | O(1)(存 iterator) | O(1)(`begin()`) | 有序,O(n) | 差:每个 node 一次指针跳转,几乎必然 cache miss | 价格范围未知、稀疏;写起来最快,面试白板首选 |
| 排序数组 + 二分 | O(log n) 查 + **O(n) 挪** | O(log n) | O(n) 挪 | O(1)(端点) | 顺序扫,极快 | 好:连续内存,预取器友好 | 价位数很少(< 64)时反而最快,因为 memmove 是向量化的 |
| 价格数组(array-of-levels) | **O(1)** | O(1) | O(1) | O(1)(维护 best 指针) | O(价格区间) | 最好:直接下标寻址 | 价格区间有界且稠密——**真实交易所的选择** |
| 二叉堆 | O(log n) | O(log n) | **O(n)** 找位置 | O(1)(堆顶) | **无序** | 中等 | 只读 top-of-book 且**从不撤单**的场景;order book 里几乎总是错选 |
| skiplist | O(log n) 期望 | O(log n) | O(1)(存 node) | O(1)(头节点) | 有序 | 比树略好(层级数组),仍多指针 | 需要有序 + 无锁并发访问时 |

**默认答案**:价格区间有界时用 array-of-levels(`price_index = (price - base_price)`),越界或极稀疏(期权链、加密长尾)退回 `std::map`。这个「先说默认,再说退化条件」的答法本身就是取舍陈述,比直接背一个结构得分高。

### 3.2.3 top-of-book 必须 O(1):不许每次搜索

最常见的失分是 `best_bid()` 里写一个 `for price in range(...)` 往下扫。正确做法是**增量维护**:

- 维护 `best_bid_idx` / `best_ask_idx` 两个整数游标。
- `add`:新单价格更优 → 游标直接跳到新价位,O(1)。
- `cancel` / 成交把某档打空:游标从当前位置**单向**往差的方向走,直到遇到非空档。
- 关键论证:游标在两个方向上的总移动量,被「价格档位数」摊还;稳态下 best 只会在少数几档间抖动,**均摊 O(1)**,最坏 O(价格区间)。把这句摊还分析说出来,是这一节唯一的加分点。

配合一个 bitmap(每档一位,64 档一个 `uint64_t`)可以把最坏情况也压到 O(区间/64):找下一个非空档 = `__builtin_ctzll` 一条指令。这是「常数因子与 cache」方向的标准答案。

### 3.2.4 同价 FIFO:intrusive 链表 + 哈希表让 cancel O(1)

价格档内部必须**先到先得**(price-time priority)。用 `std::list` + `std::unordered_map<order_id, list::iterator>` 能过,但真实系统用 **intrusive 双向链表**:`prev`/`next` 指针**长在 Order 节点自己身上**,不是外部容器的 node。

两者的差别不是风格问题:

| | `std::list<Order>` | intrusive 链表 |
| --- | --- | --- |
| 每次 add | 一次堆分配 | 零分配(节点来自预分配池) |
| 撤单时访问的 cache line | node header 一条 + Order 数据一条 | **一条**(指针与数据同 line) |
| unlink 需要 | iterator | 节点本身 |
| 一个 Order 同时挂多个链 | 不行 | 行(price level 链 + 客户端链) |

`order_id → node` 哈希表让 `cancel` 变成:查表 O(1) → 改前后邻居指针 O(1) → 节点还给 free list O(1)。**全程不遍历链表**。

这张图回答:**一个 order_id 到它在簿里的位置,要经过几跳**。

```mermaid
flowchart LR
    subgraph IDX["索引层"]
        H["order_id 哈希表"]
    end
    subgraph BOOK["价格维度"]
        BB["best_bid 游标"] --> L1["Level 100.02"]
        L1 --> L2["Level 100.01"]
        L2 --> L3["Level 100.00"]
    end
    subgraph FIFO["同价时间维度"]
        L1 --> O1["Order A 先到"]
        O1 <--> O2["Order B"]
        O2 <--> O3["Order C 后到"]
    end
    H -.->|"常数时间直达节点"| O2
    POOL["预分配 node pool 加 free list"] -.->|"按 index 发放"| O1
    POOL -.-> O2
    POOL -.-> O3
```

### 3.2.5 内存自管:为什么不用 `new`

低延迟系统里 `malloc`/`new` 的问题不是平均耗时,而是**尾延迟**:一次触发 `brk`/`mmap` 的分配可能是几微秒,而 p50 只有几十纳秒。撮合路径上一次页错误就能毁掉一整天的 p99。

标准做法三条:

1. **预分配池按 index 发放**:启动时 `vector<Order> pool(N)`,「指针」实际是 `uint32_t` 下标。好处是引用只占 4 字节(不是 8),一条 64 字节 cache line 能装下更多链接。
2. **free list 复用**:撤销的节点串成单链表,复用它自己的 `next` 字段,**不额外占空间**。
3. **节点与指针同 cache line**:把 `prev/next/price/qty/order_id` 压进 ≤ 64 字节,撤单只碰一条 line。

面试官追问「池满了怎么办」——答:**fail-fast 拒单**,不动态扩容。扩容意味着 realloc + 全部下标失效,在撮合路径上做这件事等于把最坏延迟交给运气。这和本仓 live 侧的取向一致:缺配置就硬拒,绝不静默降级(`src/quant/execution/broker_factory.py:51`)。

### 3.2.6 撮合语义:领域分在这里拿

代码写对只是及格,能说清下面这些才是 quant dev:

| 语义 | 含义 | 实现要点 |
| --- | --- | --- |
| price-time priority | 先按价优,同价按到达时间 | 价格维度用游标,时间维度用 FIFO 链表 |
| 部分成交 | 单子吃掉对手若干档后剩余挂上 | 循环:取对手 best,`fill = min(remain, level_qty)`,直到 `remain==0` 或价格越界 |
| IOC(immediate-or-cancel) | 能成多少成多少,剩余**不挂簿** | 撮合完直接丢弃 remain |
| FOK(fill-or-kill) | 要么全成要么全撤 | **先只读扫一遍**累计可成量,不够则一笔不成 |
| post-only | 只做 maker,会吃单则拒 | 挂之前比价:买价 ≥ best_ask 则拒单 |
| self-trade prevention | 同一账户不许自己成自己 | 撮合时比对 `account_id`:cancel-newest / cancel-oldest / cancel-both 三种策略,交易所各不相同 |

本仓的 `post_only` 是一路透传到 vendor 的,adapter 契约测试把它钉住了(`tests/broker/test_broker_adapters.py:1`),同一测试也验证了精度取整和 `min_cost` 拒单——这些正是「撮合语义在真实系统里长什么样」。

这张图回答:**一笔限价买单进来,系统内部依次发生什么**。

```mermaid
sequenceDiagram
    participant C as "客户端"
    participant B as "OrderBook"
    participant P as "node pool"
    participant A as "asks 侧"
    C->>B: add_limit_order 买 100.02 数量 500
    B->>A: 读 best_ask 游标 常数时间
    A-->>B: 100.02 档 剩余数量 300
    B->>A: 成交 300 并 unlink 已空节点
    B->>A: 游标下移到下一非空档 100.03
    Note over B,A: 100.03 高于买价 撮合停止
    B->>P: 申请节点 存剩余 200
    P-->>B: 返回下标 4711
    B->>B: 挂到 bids 100.02 档尾部 并更新 best_bid 游标
    B-->>C: 返回成交 300 剩余 200 已挂
```

### 3.2.7 60 行以内的白板骨架

说明性代码,面试白板用。Python 版故意用 `dict[int, deque]` 表达「价格 → FIFO」,C++ 版换什么在下面表里说清楚。

```python
from collections import deque

class Book:
    def __init__(self) -> None:
        self.bids: dict[int, deque[int]] = {}   # price -> deque[order_id]
        self.asks: dict[int, deque[int]] = {}
        self.orders: dict[int, list] = {}       # id -> [side, price, qty]
        self.best_bid_p: int | None = None
        self.best_ask_p: int | None = None

    def _touch(self, side: str, price: int) -> None:
        """新价位进簿时增量修正最优档——不搜索。"""
        if side == "B":
            if self.best_bid_p is None or price > self.best_bid_p:
                self.best_bid_p = price
        else:
            if self.best_ask_p is None or price < self.best_ask_p:
                self.best_ask_p = price
```

```python
    def add(self, oid: int, side: str, price: int, qty: int) -> list:
        book, opp = (self.bids, self.asks) if side == "B" else (self.asks, self.bids)
        fills = []
        while qty > 0 and self._crosses(side, price):
            bp = self.best_ask_p if side == "B" else self.best_bid_p
            q = opp[bp]
            top = q[0]
            take = min(qty, self.orders[top][2])
            self.orders[top][2] -= take
            qty -= take
            fills.append((top, oid, bp, take))
            if self.orders[top][2] == 0:      # 该单吃完:出队并回收
                q.popleft(); del self.orders[top]
            if not q:                          # 该档打空:游标增量下移
                del opp[bp]; self._recompute(side)
        if qty > 0:
            book.setdefault(price, deque()).append(oid)
            self.orders[oid] = [side, price, qty]
            self._touch(side, price)
        return fills
```

```python
    def cancel(self, oid: int) -> bool:
        rec = self.orders.pop(oid, None)
        if rec is None:
            return False                       # 已成交或不存在:正常竞态,不抛异常
        side, price, _ = rec
        book = self.bids if side == "B" else self.asks
        book[price].remove(oid)                # ← Python 版这里是 O(k),C++ 版 O(1)
        if not book[price]:
            del book[price]
            self._recompute(side)
        return True
```

`deque.remove` 是这个骨架唯一的 O(k) 步骤,必须**主动指出来**并说明真实实现怎么改。改法在下表:

| Python 骨架 | C++ 生产版 | 为什么 |
| --- | --- | --- |
| `dict[int, deque]` | `std::array<Level, N>` 或 `std::map<Px, Level>` | 稠密价格用下标寻址;稀疏才用树 |
| `deque[order_id]` | Level 内 intrusive 双向链表(`head`/`tail` 存 `uint32_t` 下标) | 撤单 O(1),不 remove 扫描 |
| `dict[oid, list]` | `std::unordered_map<OrderId, uint32_t>` 或开地址表 | 避免链式冲突的指针跳转 |
| 隐式 GC | 预分配 `vector<Order>` + free list | 撮合路径零分配,尾延迟可控 |
| `best_*_p` 标量 | 标量游标 + 每档 bitmap + `ctzll` | 最坏情况也是常数级指令 |

进一步的领域展开——为什么 order book 长这样、行情怎么送到你手上——见[第 8 章 · 市场微结构与交易系统](08-market-microstructure.md)。

---

## 3.3 其余高频设计题

### 3.3.1 LRU 与 LFU

LRU 是「哈希表 + 双向链表」,五分钟必须写完,不是考点而是**门槛**。真正的考点是三个追问:

- **为什么必须双向链表**:单向链表删除需要前驱,查前驱是 O(n);双向让 `unlink` 是 O(1)。
- **哨兵头尾节点**:省掉四个 `if node is None` 分支,写起来比「优雅」重要——白板上分支越少 bug 越少。
- **并发怎么办**:整锁会让 LRU 变成吞吐瓶颈。工业解法是分段(每段一把锁)或 **CLOCK 近似**:每项一个 reference bit,淘汰时环形扫描,把置位的清零并跳过——用近似换掉链表维护。

LFU 的 O(1) 解法是**频次桶**:`freq → 该频次的双链表`,再维护 `min_freq`。访问一次就把节点从 `freq` 桶挪到 `freq+1` 桶,若原桶空且等于 `min_freq` 则 `min_freq += 1`。LFU 的真实缺陷是**历史霸占**:早期高频项永远淘汰不掉,所以生产里用 **LFU with aging**(周期性把所有计数右移一位)或 TinyLFU(用 Count-Min Sketch 记频次 + 窗口 LRU 做准入)。

### 3.3.2 Rate limiter:四种算法的边界误差

| 算法 | 状态大小 | 允许突发 | 边界误差 | 典型错法 |
| --- | --- | --- | --- | --- |
| token bucket | 2 个数(令牌数 + 上次补充时间) | **允许**,上限 = 桶容量 | 无「边界」概念,平滑 | 用定时器线程补令牌;正解是**惰性计算**:请求到达时按时间差补 |
| leaky bucket | 队列或 1 个数 | **不允许**,输出恒速 | 无 | 把它当 token bucket 用——两者的差别就是「允不允许突发」 |
| sliding window log | O(请求数) | 精确 | **0** | 存全部时间戳,高 QPS 下内存爆炸 |
| sliding window counter | 2 个计数(当前窗 + 上一窗) | 近似 | 最大约 **±(上一窗计数 × 重叠比例)** 的估计偏差 | 忘了加权:正解是 `prev * (1 - elapsed/W) + curr` |
| fixed window counter | 1 个计数 | 边界处**双倍** | 最坏 **2×** 限额 | 拿它交差;面试官问「窗口交界处会怎样」就答不上来 |

一句话选型:**对外 API 用 token bucket**(容忍客户端突发),**对下游保护用 leaky bucket**(保护下游恒速),**分布式计数用 sliding window counter**(状态小,误差可算)。

本仓的限频落在 `RiskManager` 的 pre-trade 逐单闸里,和仓位上限/毛敞口/价格带同一层(`src/quant/execution/risk.py:53`)——限频在交易系统里不是「防刷」,是**防止 bug 把账户打爆**。

### 3.3.3 流式统计:送分但很多人答不深

这一档题的共同形态是:**数据只过一遍,内存必须是常数或对数级**。评分不看你会不会,看你能不能说出**误差保证**。

| 算法 | 回答什么问题 | 空间 | 误差保证 | 面试必须补的一句 |
| --- | --- | --- | --- | --- |
| **Welford 在线均值方差** | 流式均值/方差 | O(1) | 数值稳定,无灾难性抵消 | 朴素的 `E[x²]-E[x]²` 在均值远大于标准差时会算出**负方差**;Welford 是唯一正确写法 |
| **EWMA** | 有遗忘的均值/方差 | O(1) | 有偏(初期),需 bias correction | `α = 2/(N+1)` 与「半衰期 = ln2/ln(1-α)」的换算要能口算;交易里用它做波动率估计 |
| **单调队列** | 滑动窗口最大/最小 | O(窗口) 最坏,均摊小 | 精确 | 每个元素**进队一次出队一次** → 均摊 O(1),这是唯一要证的点 |
| **reservoir sampling** | 从未知长度流里等概率抽 k 个 | O(k) | 精确等概率 | 第 i 个元素以 `k/i` 概率替换随机一个;归纳证明能说 30 秒 |
| **Count-Min Sketch** | 频次估计 | O(w·d) | **只高估不低估**,误差 ≤ ε·N,概率 1-δ,`w=⌈e/ε⌉ d=⌈ln(1/δ)⌉` | 「只高估」这个单侧性是它能用于「找 heavy hitter」的原因 |
| **HyperLogLog** | 基数(去重计数) | 约 12 KB → 1.6% 标准误 | 相对误差 ≈ `1.04/√m` | 靠「最长前导零个数」估基数;可**合并**(取每桶最大值)是它在分布式里赢的原因 |
| **t-digest** | 流式分位数 | O(压缩参数) | 尾部(p99)相对误差小,中位数误差大 | 刻意把精度分配给尾部——这正是风控要的;GK 算法则是均匀误差 |

三个高频追问的标准答法:

- **「怎么算流式的 p99」** → t-digest(尾部精度高、可合并);若分位数点固定且只要近似,用固定桶直方图更简单。
- **「Count-Min 和 Bloom filter 的关系」** → 同一族:Bloom 答「在不在」(单 bit),Count-Min 答「有几个」(计数器),都是**多哈希 + 单侧误差**。
- **「这些能合并吗」** → HLL 能(取 max)、Count-Min 能(逐位相加)、t-digest 能(合并质心)、reservoir 能(按权重),Welford 也能(并行归并公式)。**可合并性 = 能不能上 MapReduce**,这是真正的分水岭。

本仓的在线统计出现在衰减监控与风控侧;`RiskManager` 的 kill-switch 三态(`ACTIVE | REDUCING | HALTED`,`src/quant/execution/risk.py:34`)就是「流式统计的输出驱动状态机」的实例:回撤统计一旦触线,latch 到 HALTED 直到显式 `resume()`——**不许自动恢复**,因为自动恢复等于把统计噪声接到下单按钮上。

---

## 3.4 数值稳定性:大厂几乎不问,quant 必问

### 3.4.1 底层事实(要能一句话说出来)

- IEEE 754 double:1 符号 + 11 指数 + 52 尾数,约 **15.95 位十进制有效数字**;`2⁵³ = 9007199254740992` 之后整数不再连续。
- **ULP**(unit in the last place):在 1.0 附近约 `2.2e-16`,在 1e6 附近约 `1.2e-10`。「误差」必须相对于量级说,绝对阈值 `abs(a-b) < 1e-9` 在大数上是错的。
- **灾难性抵消**:两个相近的大数相减,有效位被消掉。`(1e16 + 1) - 1e16 == 0.0` —— 这不是 bug,是表示能力耗尽。
- `0.1 + 0.2 != 0.3`:十进制小数在二进制里无限循环。金额永远不用 float。

### 3.4.2 「这个操作会不会炸」速查表

| 操作 | 会不会炸 | 为什么 | 正确做法 |
| --- | --- | --- | --- |
| 长序列 `sum()` | **会** | 误差随 n 线性累积,最坏 O(n·ε) | Kahan 补偿求和(误差 O(ε))或 Neumaier(修正大小项顺序);NumPy 的 `sum` 已用 pairwise,误差 O(ε·log n) |
| 方差 = `E[x²] - E[x]²` | **会** | 均值远大于标准差时灾难性抵消,可得**负方差** | Welford 单遍在线,或「两遍法」先算均值再算离差平方和 |
| 收益率累乘 `∏(1+r)` | 长序列会下溢/上溢 | 20 年日频 = 5000 项连乘 | 取对数求和再 `exp`;本仓的组合收益一律在对数或加法空间聚合 |
| 协方差矩阵求逆 | **常炸** | 标的数接近样本数时条件数爆炸 | 先看条件数;用 Ledoit-Wolf 收缩或对角加载;解线性方程组用 Cholesky 而不是显式求逆 |
| Cholesky 分解失败 | 是**信号**不是 bug | 矩阵不正定 = 你的协方差估计有问题(样本不足/重复列) | 别 try-except 吞掉:去掉共线列或收缩后重估 |
| 价格用 float | **会** | tick 是 0.01 的倍数,float 表示不精确,比较与取整都出错 | 用**整数 tick**:`price_ticks = round(price / tick_size)` |
| 金额用 float | **会** | 分位累加误差最终对不上账 | `Decimal`,或整数「最小货币单位」 |
| 浮点相等比较 | **会** | 见 ULP | 相对容差:`abs(a-b) <= rtol*max(abs(a),abs(b)) + atol` |
| 求解器报「数值困难」 | 往往**不是求解器的错** | 本仓踩过:判定「Clarabel 数值脆弱」,真因是**调用方没做变量缩放**,求解器报的是实情 | 先看输入的量纲跨度,再怪库 |

最后一行是本仓的真实事故(教训 19):**把「库有 bug」当结论之前,先检查自己给了什么输入**。这个故事在行为面里是个好素材——见[第 12 章 · 行为面与项目叙事](12-behavioral-narrative.md)。

---

## 3.5 概率与组合:Jane Street 一档的 10 个母题

给的是**一句话解法核心**,不是推导。面试里的正确节奏是先说这句核心,面试官点头再展开。

| # | 母题 | 一句话核心 | 典型题面 |
| --- | --- | --- | --- |
| 1 | 条件概率与 Bayes | 先写出**样本空间的分割**,再套 `P(A|B) = P(B|A)P(A)/P(B)`;所有反直觉都来自忽略基础率 | 三门问题、疾病检测假阳性、「两个孩子」 |
| 2 | 期望的线性性 | **不需要独立**。把目标拆成指示变量之和,分别求期望再相加 | n 个人随机戴帽子的匹配数期望 = 1;逆序对期望 = C(n,2)/2 |
| 3 | 鞅与停时 | 找到一个鞅,用**可选停时定理** `E[M_τ] = M_0` 直接列一个等式解出答案 | 赌徒破产概率、抛硬币出现特定模式的期望次数(ABRACADABRA) |
| 4 | 随机游走首达时 | 对称游走首次到 ±a 的期望步数 = `a²`;从 i 到 0 或 N 的到达概率 = 线性插值 `i/N` | gambler's ruin、股价触及止损的期望时间 |
| 5 | Poisson 过程 | 无记忆性 + 间隔是指数分布;**合并**仍是 Poisson(率相加),**稀释**也是 | 订单到达流建模、「下一笔成交等多久」 |
| 6 | 生日 / 球盒 | 生日:`n ≈ 1.177√d` 时碰撞概率 50%(d=365 → 23);球盒:空盒数期望 = `n(1-1/n)^m` | 哈希碰撞、生日攻击 |
| 7 | 马尔可夫链稳态 | 解 `πP = π` 且 `Σπ=1`;可逆链用**细致平衡** `π_i P_ij = π_j P_ji` 一步出答案 | 随机游走在图上的稳态 ∝ 度数;PageRank |
| 8 | 最优停止 / 秘书问题 | 看过前 `n/e`(约 37%)不选,之后选第一个比前面都好的;成功率也是 `1/e` | 招聘/相亲问题;变体是**已知分布**时改用阈值规则 |
| 9 | 抽卡期望 | coupon collector:`n·H_n ≈ n·ln n + 0.577n`;拆成 n 段几何分布用线性性 | 集齐 n 种卡的期望抽数 |
| 10 | 扑克与骰子对赌 | 先算**样本空间大小**(组合数),再算有利事件;对赌题用「期望 EV 与方差」判断是否接 | 同花顺概率、「先掷出 6 者赢」的先手优势 |

**做市直觉题**(Jane Street 特色)另有一层:给你一个赌局,问你报什么价。答法框架是三步——① 算公平价(期望);② 说你的不确定性来源(方差/信息不对称);③ **报一个双边价并说明价差的理由**。只算出期望而不敢报价,是这一轮最典型的失分。

---

## 3.6 复杂度之外的真实性能

同为 O(n log n),差距可以是一个数量级。这些数字要能张口就来(数量级即可,不必精确):

| 现象 | 数量级 | 原因 |
| --- | --- | --- |
| `std::sort` vs C 的 `qsort` | 快约 **2–3×** | `qsort` 的比较器是**函数指针**,不可内联;`std::sort` 的仿函数被模板特化后内联 |
| L1 命中 vs 主存 | 约 **1 ns vs 100 ns**,100× | 内存墙;这就是所有 cache 优化的动机 |
| 数组遍历 vs 链表遍历 | **快约 10×** | 数组连续 → 硬件预取器有效 + 一条 cache line 装多个元素;链表每次跳转都是随机访问 |
| 分支预测失败 | 约 **15–20 个周期** | 流水线冲刷;数据依赖的分支(如 `if (a[i] > x)`)在随机数据上最差 |
| 哈希表负载因子 0.9 | 相比 0.5 慢**数倍**,最坏退化到 O(n) | 链式法链变长;开地址法聚簇(clustering)导致长探测序列 |
| 一次 `malloc` 触发系统调用 | 微秒级,是常规分配的 **100×+** | 尾延迟杀手;撮合路径必须预分配 |

### 「还能更快吗」的三个方向

面试官问这句时,**一定还有东西可答**。按顺序试:

1. **算法降阶**:O(n²) → O(n log n) → O(n)。找有没有单调性可利用(二分/双指针)、有没有重复计算可缓存(DP/前缀和)、有没有更强的数据结构(堆/并查集/线段树)。
2. **常数因子与 cache**:换连续内存布局(SoA 代替 AoS)、消除分支(用算术代替 `if`)、批量化(一次处理 8 个 → SIMD)、避免分配(对象池)、减少间接层(intrusive 代替容器 node)。
3. **换问题定义**:精确 → 近似(HLL/Count-Min/t-digest);在线 → 离线预计算;通用 → 利用输入的特殊结构(价格有界 → array-of-levels)。**这个方向永远可答**,即使前两个已经到头。

本仓的例子是方向 1 + 3 的组合:研究闸用 `VectorEngine` 的纯矩阵实现(`weights × returns − turnover × cost`),廉价到能跑几千次;只有过闸的少数才付 `NautilusEngine` 的执行仿真成本——`engine_for(mode)` 就是这个分流(`src/quant/backtest/__init__.py:25`)。**先跑便宜的闸,只让幸存者付贵的钱**,这是「换问题定义」在系统层面的样子。

---

## 3.7 白板作答协议

代码写对但**过程演得难看**,一样挂。协议本身可以背:

```mermaid
flowchart LR
    A["1 澄清 5 分钟"] --> B["2 朴素解加复杂度 5 分钟"]
    B --> C["3 说优化方向 5 分钟"]
    C --> D["4 写代码 20 分钟"]
    D --> E["5 自己举 edge case 跑一遍 7 分钟"]
    E --> F["6 说测试怎么写 3 分钟"]
    A -.->|"跳过这步是最大失分"| D
```

| 阶段 | 分钟 | 必须说出口的话 | 失分动作 |
| --- | --- | --- | --- |
| 澄清 | 5 | 「n 的量级是多少」「有负数吗」「重复元素怎么处理」「要返回下标还是值」「内存有限制吗」 | 一句不问直接开写 |
| 朴素解 | 5 | 「暴力是 O(n²),我先确认理解对了」 | 憋着想最优解,白板上沉默三分钟 |
| 优化方向 | 5 | 「瓶颈在重复计算 X,我想用 Y 消掉它,代价是 O(n) 额外空间」 | 直接开写最优解,面试官不知道你在干嘛 |
| 写代码 | 20 | 边写边说不变量:「循环里我维持的是……」 | 变量名 `a b c tmp2`;不写就默默改 |
| 自测 | 7 | 主动挑**空输入、单元素、全相同、最大规模**四个跑 | 写完说「应该没问题」 |
| 测试策略 | 3 | 「单测覆盖边界,再写一个和暴力解对拍的 property test」 | 只说「写几个 unit test」 |

**对拍(property-based)这一句是隐藏加分项**。本仓的测试策略正是这个取向:不写 golden 文件,写不变量——截断不变性、价格缩放不变性、存储归一化(乱序 + 重复的 vendor 行必须归一成同一 bars),都在 `tests/integration/test_data_misuse_invariants.py:1`。能举出「我用 property test 抓到过什么」比说「我会写测试」高一档。

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| 18 模式的识别与套用 | ●●● | ●●● | 读完题干 30 秒内定位模式,并说得出为什么 |
| 手写 order book | — | ●●● | 五种结构的取舍 + top-of-book 摊还 O(1) + cancel O(1) + 内存池 |
| LRU / LFU | ●●● | ●● | LRU 五分钟写完;能答并发退化与 CLOCK 近似 |
| Rate limiter | ●● | ●● | 四算法对比 + 各自边界误差公式 |
| 流式统计 | ●● | ●●● | 说得出误差保证、空间界、**可合并性** |
| 数值稳定性 | ● | ●●● | Welford / Kahan / 整数 tick / Cholesky 失败是信号 |
| 概率与组合 | ● | ●●●(JS 一档) | 10 母题一句话核心;做市题要敢报双边价 |
| 真实性能与 cache | ●● | ●●● | 说得出数量级;「还能更快吗」三方向 |
| 白板协议 | ●●● | ●●● | 时间分配 + 主动 edge case + 提对拍测试 |
| 状态机题 | ●● | ●●● | 显式转移表优于散落的 if,见本仓锚点 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| 状态机题在真实系统里的样子:显式 `_ALLOWED` 转移表 + 三集合 | `src/quant/broker/order_state.py:22` |
| 策略对象(Strategy 模式)的 Protocol 形态,3 个实现 | `src/quant/execution/protections.py:63` |
| 限频/仓位/敞口的 pre-trade 逐单闸 | `src/quant/execution/risk.py:53` |
| kill-switch 三态 latch,不自动恢复 | `src/quant/execution/risk.py:34` |
| fail-fast:缺配置硬拒,绝不静默降级 | `src/quant/execution/broker_factory.py:51` |
| 便宜闸先跑、贵闸只跑幸存者 | `src/quant/backtest/__init__.py:25` |
| property 测试而非 golden 文件 | `tests/integration/test_data_misuse_invariants.py:1` |
| 撮合语义(post_only / 精度取整 / min_cost)的 adapter 契约测试 | `tests/broker/test_broker_adapters.py:1` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| 「设计一个 order book」 | 价格维度看稠密度:有界稠密用 array-of-levels 下标寻址,稀疏用 `std::map`;同价维度用 intrusive 双链表保 FIFO;`order_id → node` 哈希表让 cancel O(1);best 用游标增量维护,均摊 O(1),配 bitmap + ctz 把最坏也压成常数级;节点走预分配池 + free list,撮合路径零分配。 |
| 「top-of-book 怎么做到 O(1)」 | 不搜索,增量修正:新单更优则游标直接跳;打空档时游标单向走到下一非空档,总移动量被档位数摊还,所以均摊 O(1);要严格常数就每档一位 bitmap,`ctzll` 一条指令找下一档。 |
| 「LRU 并发怎么办」 | 整锁会让它成为吞吐瓶颈;分段锁按 key 哈希分片,或换 CLOCK 近似——每项一个 reference bit,淘汰时环扫描清位,用近似换掉链表维护。 |
| 「怎么算流式 p99」 | t-digest:把精度按分位数分配,尾部质心细、中间粗,正好匹配风控只关心尾部;而且可合并,能在分布式下聚合。要更简单就固定桶直方图,代价是分位数点必须预先定死。 |
| 「为什么方差不能用 E[x²]-E[x]²」 | 均值远大于标准差时两个大数相减发生灾难性抵消,有效位被消光,能算出负方差;用 Welford 单遍在线更新,数值稳定且只过一遍数据。 |
| 「价格为什么不用 float」 | tick 是 0.01 的倍数,二进制表示不精确,比较、取整、累加都会出错;一律用整数 tick(`round(price/tick_size)`),金额用 decimal 或最小货币单位。 |
| 「还能更快吗」 | 三个方向:算法降阶(找单调性/重复计算/更强结构)、常数因子与 cache(连续布局、去分支、批量化、去分配)、换问题定义(精确换近似、在线换预计算、通用换利用输入结构)。 |
| 「你怎么保证代码是对的」 | 边界单测 + 与暴力解对拍的 property test;我在数据层就是这么做的——不写 golden 文件,写截断不变性和缩放不变性这类不变量,乱序重复的输入必须归一成同一份 bars。 |

---

下一章把镜头从「一道题」拉到「一台机器」:进程与页表、TCP 与组播、B+ 树与 LSM、列存与幂等——[第 4 章 · 操作系统 · 网络 · 存储引擎](04-systems-storage.md)。
