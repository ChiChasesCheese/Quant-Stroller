# 2 · 语言与运行时内核

> 一句话定位:这一章换的分是「语言细节轮」和「性能问题的物理直觉」。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - **延迟数字要能换算成直觉**:L1 约 1 ns、DRAM 约 100 ns、NVMe 随机读约 20 µs、同机房 RTT 约 0.5 ms、跨美东西 RTT 约 60 ms。1000 万 msg/s 意味着**单核每条消息 100 ns 预算**——等于一次 DRAM miss。
    - **CPython 里一切都是指针**。`list` 是指针数组,`dict` 的保序是 compact 布局的**副作用**后来才写进语言规范,pandas 的 `object` dtype 灾难就是"数组里装的全是指针"。
    - **并发三选一有确定答案**:CPU-bound → 多进程;IO-bound → 线程池或 asyncio;第三条路是**在 C 扩展里释放 GIL**(NumPy/BLAS 的大块计算跑在 GIL 之外)。
    - **进程池的心智模型不是 fork-per-task,而是长活 worker + 任务队列**。由此派生三类 bug:陈旧的全局状态、不可 pickle 的闭包、共享的随机种子。
    - **并行没引入偏差要能被证明**,不是靠"看起来一样"——本仓用"并行结果与串行 bit-identical"的测试钉住(`src/quant/alpha/library.py:270`)。
    - **pandas 慢在哪一层是可诊断的**:dispatch 层 / dtype 层 / 内存布局层 / 复制层,四层各有各的修法。
    - **C++ 只需要 20%**:RAII 与所有权、move、vtable 代价、cache line 与 false sharing、内存序三档。低延迟热路径禁 `new`/异常/虚函数,order book 用预分配节点池 + free list + intrusive 链接。
    - **类型系统是工程杠杆不是装饰**:`Protocol` 是结构化(你不拥有实现方),ABC 是名义化(你拥有实现方且要给默认实现);`NewType` 让非法状态不可表示。

---

## 2.1 延迟数字:必背表与它的换算

面试里问延迟数字,考的不是记忆力,是**你能不能用它反推架构**。所以这张表多一列:这个数字在面试里回答什么问题。

| 操作 | 量级 | 若 L1 = 1 秒,则它是 | 它在面试里回答什么问题 |
| --- | --- | --- | --- |
| L1 缓存命中 | ~1 ns(约 4 个周期) | 1 秒 | 为什么数据布局比算法常数更重要 |
| L2 命中 | ~4 ns | 4 秒 | 为什么小对象扎堆放能提速 |
| L3 命中(跨核共享) | ~15–20 ns | 20 秒 | 为什么跨核共享变量贵、false sharing 为什么致命 |
| 分支预测失败 | ~5 ns | 5 秒 | 为什么热路径要写成无分支或可预测分支 |
| 无竞争的原子 CAS / mutex | ~15–20 ns | 20 秒 | 无锁不等于免费;高竞争下会退化几个量级 |
| **主存随机访问(DRAM)** | **~100 ns** | 1.7 分钟 | **一次 cache miss 吃掉 100 次 L1**;它是 1000 万 msg/s 的整个单条预算 |
| 上下文切换 | ~1–5 µs | ~1 小时 | 为什么低延迟系统用忙轮询而不是阻塞等待 |
| 系统调用 | ~0.5–1 µs | ~15 分钟 | 为什么要 kernel bypass、为什么批量 syscall |
| **NVMe SSD 随机 4 KB 读** | **~20–100 µs** | 5–28 小时 | 为什么热数据必须常驻内存;为什么列式存储值得 |
| 同机房 RTT(内核 TCP) | ~0.2–0.5 ms | ~3–6 天 | 一次网络往返 = 几千次磁盘读的时间;为什么要批量、要流水线 |
| 同机房 RTT(kernel bypass) | ~5–10 µs | 1.5–3 小时 | 为什么交易所同机房托管值这个钱 |
| 机械硬盘寻道 | ~5–10 ms | 2–4 个月 | 为什么随机写要变成顺序追加(LSM / append-only log) |
| 美东 ↔ 美西 RTT | ~60–70 ms | ~2 年 | 为什么策略不能跨大陆做同步调用 |
| 纽约 ↔ 伦敦 RTT | ~70–80 ms | ~2.5 年 | 跨市场套利的物理下限就是光速 |

**三个必须能当场做的换算:**

1. **一个美股交易日 = 6.5 小时 = 23,400 秒**。日频策略每天只有一次决策机会 → 一年 252 个样本。这解释了为什么日频研究永远样本饥饿,以及为什么统计闸要那么严([第 10 章 · 统计闸门与反自欺](10-statistics-honesty.md))。
2. **1000 万 msg/s 单核 = 每条消息 100 ns**。这正好是一次 DRAM 随机访问。所以行情解析路径**必须**做到:零分配、零锁、数据结构塞进 cache、批量处理摊薄固定开销。这是"低延迟市场数据系统"这道高频设计题的物理底座([第 8 章 · 市场微结构与交易系统](08-market-microstructure.md))。
3. **µs 与 ms 差 1000 倍,ms 与 s 差 1000 倍**。面试里说错量级比说错数字严重得多。一个稳妥的口径:"内存百纳秒级、本地盘几十微秒级、同机房网络亚毫秒级、跨大陆几十毫秒级"。

表里三行(上下文切换、系统调用、kernel bypass RTT)是**操作系统与网络轮的入口**:为什么忙轮询打得过阻塞等待、为什么要绕开内核协议栈、`UDP multicast` 为什么配独立 TCP gap-fill 通道——这些往下一层的展开在[第 4 章 · 操作系统 · 网络 · 存储引擎](04-systems-storage.md)。本章只负责把数字变成直觉。

---

## 2.2 CPython 运行时:一切都是指针

### 2.2.1 对象模型与内存回收

每个 Python 对象在 64 位上至少带 16 字节头:**引用计数** + **类型指针**。一个 `int` 对象约 28 字节,一个空 `list` 对象约 56 字节(不含元素缓冲区)。

- **引用计数为主**:`refcount` 归零立即释放。优点是确定性(离开作用域即回收),缺点是每次赋值都要改一个内存位置——这也是 GIL 存在的直接原因之一(refcount 的更新必须是原子的,否则要么加锁要么用原子操作,两者都贵)。
- **分代 GC 只处理循环引用**:三代(0/1/2),阈值默认 `(700, 10, 10)`。只有**容器类型**进 GC 追踪;`int`/`str` 这类不含引用的对象根本不进。
- **`__del__` + 循环引用**在老版本会让对象泄漏;Python 3.4 之后可回收,但顺序不保证——所以**不要把资源释放写进 `__del__`**,用上下文管理器。

**面试可直接背的一句**:"CPython 用引用计数做即时回收,分代 GC 只是用来打破循环引用的补丁。所以 Python 的内存问题通常不是'GC 没跑',是'你还持有引用'——比如一个模块级的缓存字典。"这句话直接连到 §2.4 的 loky 陈旧缓存坑。

### 2.2.2 省内存与省时间的四个具体机制

| 机制 | 做了什么 | 收益 | 代价 |
| --- | --- | --- | --- |
| `__slots__` | 用固定偏移的槽位代替每实例 `__dict__` | 实例内存降约 40–60%,属性访问少一次哈希查找 | 不能动态加属性;多继承受限;没有 `__weakref__`(除非显式声明) |
| 小整数缓存 | `[-5, 256]` 的 `int` 是单例 | 避免高频小整数的分配 | 导致 `is` 在小整数上"看起来能用",大整数上失效——经典面试陷阱 |
| 字符串驻留(interning) | 标识符样式的字符串在编译期驻留 | dict 键比较先比指针,命中即 O(1) 比较 | 运行期拼出来的字符串**不驻留**,`is` 比较会翻车 |
| `lru_cache` | 结果缓存 | 本仓 `settings()` maxsize=1(`src/quant/config.py:92`)、`market_config` maxsize=16(`src/quant/config.py:104`)、交易日历(`src/quant/core/clock.py:91`) | **缓存是全局可变状态**——本仓的测试必须在 `setenv` 之后调 `cache_clear()`,否则配置改不动 |

### 2.2.3 三个容器的真实布局

| 容器 | 真实布局 | 关键复杂度 | 面试常问的"为什么" |
| --- | --- | --- | --- |
| `list` | **指针数组**(不是值数组)+ 尾部超额分配,增长约 1.125 倍 | `append` 摊还 O(1);`pop()` O(1);`insert(0, x)` 与 `pop(0)` **O(n)** | `insert(0,x)` 要把后面 n 个**指针**整体 `memmove` 一格。要头部插入用 `collections.deque`(分块双向链表,两端 O(1)) |
| `dict` | **compact dict**:一个稠密的 `entries` 数组(按插入序追加)+ 一个稀疏的 `indices` 索引数组(元素宽度随容量从 int8 升到 int64) | 平均 O(1);扩容 O(n) | **保序是内存布局的副作用**:遍历的是稠密数组,自然就是插入序。3.6 是实现细节,3.7 起才写进语言规范。这个"先有实现后有规范"的故事是很好的答案 |
| `set` | 开放寻址哈希表,无 `entries` 数组 | 平均 O(1) | 所以 `set` **不保序**——它没有那个稠密数组。问"为什么 dict 有序 set 无序"时,答布局而不是答"设计者决定" |

**由此派生的一条 quant 相关判断**:`list` 是指针数组 → 一个一百万元素的 Python `list[float]` 要存一百万个指针(8 MB)**加上**一百万个 float 对象(24 MB 起),而 `np.ndarray` 只要 8 MB 连续内存。这是 §2.5 的起点。

---

## 2.3 GIL 与并发模型三选一

### 2.3.1 决策图

这张图回答:给定一个要加速的任务,我该选哪条路。

```mermaid
flowchart TD
    START["要加速的任务"] --> Q1{"瓶颈在 CPU 还是在等待?"}
    Q1 -->|"等待 网络 磁盘 子进程"| IO{"并发量多大?"}
    Q1 -->|"CPU 算不过来"| CPU{"热点在不在 C 扩展里?"}

    IO -->|"几十到几百"| T["ThreadPoolExecutor 最省心"]
    IO -->|"几千以上 或需要取消与超时语义"| A["asyncio 事件循环"]

    CPU -->|"在 NumPy BLAS pandas 内核里"| C["第三条路 C 扩展内已释放 GIL 调线程即可"]
    CPU -->|"在纯 Python 代码里"| MP{"任务之间有共享大对象吗?"}
    MP -->|"没有 或可在 worker 内重建"| P["进程池 joblib loky 或 multiprocessing"]
    MP -->|"有 且很大"| P2["进程池 + worker 内缓存 并用 run_id 做命名空间"]

    T --> DONE["收工"]
    A --> DONE
    C --> DONE
    P --> DONE
    P2 --> DONE
```

**GIL 的准确说法**:GIL 保证同一时刻只有一个线程在执行 **Python 字节码**。它在两种时刻被释放:① 阻塞式 IO 系统调用期间;② C 扩展显式 `Py_BEGIN_ALLOW_THREADS` 期间。默认每 5 ms(`sys.setswitchinterval`)检查一次是否让出。

所以三句话可以背:

- "IO-bound 用线程有效,因为线程在等 IO 时**不持有** GIL。"
- "CPU-bound 用线程无效,因为它们在抢同一把锁——加线程只增加切换开销。"
- "NumPy 的大矩阵运算是 CPU-bound 但**用线程有效**,因为计算发生在释放了 GIL 的 C 代码里。这是第三条路,很多人不知道。"

(2026 补充:CPython 3.13 起有实验性的 free-threaded 构建(PEP 703)可关闭 GIL,但要求扩展重新适配、且单线程性能有折损。面试里提一句表示你在跟进即可,不要把它当成生产方案。)

### 2.3.2 asyncio 的机制与成本

| 维度 | 线程 | 协程(asyncio) |
| --- | --- | --- |
| 调度者 | 操作系统,**抢占式** | 事件循环,**协作式** |
| 切换成本 | ~1–5 µs(内核态往返) | ~0.1 µs 量级(函数帧切换) |
| 每个的内存 | 栈默认 8 MB 虚拟(实际按页提交) | 数百字节到几 KB |
| 竞态发生在哪 | **任意两条字节码之间** | **只在 `await` 点** |
| 一个阻塞调用的后果 | 只阻塞该线程 | **阻塞整个事件循环** |

**`await` 点的意义是本节最值钱的一句话**:协程之间的交错只发生在 `await`。这意味着两个 `await` 之间的代码是原子的——你可以在不加锁的情况下读改写共享状态,只要中间没有 `await`。反过来:**一个忘了 `await` 的同步阻塞调用(比如 `requests.get` 或 `time.sleep`)会冻结整个事件循环**,这是 asyncio 最常见的生产事故。

### 2.3.3 本仓的三个真实选择

| 场景 | 选择 | 代码位置 | 为什么 |
| --- | --- | --- | --- |
| 因子闸批量评测(纯 Python + pandas,CPU-bound) | `Parallel(n_jobs, backend="loky")` 多进程 | `src/quant/experiment/alpha_queue.py:205` | 每个候选都要跑一遍统计闸,彼此独立;GIL 让线程池无效 |
| 同上,`n_jobs == 1` 的退化路径 | 走进程内共享 bundle 缓存 | `src/quant/experiment/alpha_queue.py:202` | 串行时不需要跨进程传 panel,直接共享内存里的那一份 |
| vendor 数据归档抓取(IO-bound) | `ThreadPoolExecutor` | `scripts/eodhd_archive.py:322` | 瓶颈是 HTTP 往返;线程在等待时不持 GIL |
| 全仓**唯一**的 async 面 | `DataSource` 的可选 `async def stream_bars` | `src/quant/data/base.py:38`(ABC 本体 `src/quant/data/base.py:16`) | 只有"持续订阅推送"这一个语义天然是流式的 |

**最后一行是一个可以直接讲的 senior 判断**:这套系统 425 个源文件、24 个子包,只有**一个** async 方法。批量回测、数据落盘、CLI 全部是同步的——因为它们的并发度是"几十个任务",用进程池或线程池就够,而 async 化会把**整条调用链**染色(async 函数只能被 async 函数 `await`),给测试和栈追踪都增加成本。

面试答法:"**没必要 async 化的地方别 async 化**。async 的收益在于单线程扛住上万个并发连接;我的负载是几十个批任务,收益为零而传染成本为正。我只在一个天然流式的接口上开了 async 口子,而且是**可选**方法——不实现它的 adapter 完全不受影响。"

---

## 2.4 多进程的两个真实坑

这一节是本章面试价值最高的部分,因为它是**只有真的把并行跑上生产才会踩到**的东西。

### 2.4.1 心智模型的修正

大多数人对进程池的默认想象是"每个任务 fork 一个新进程,任务结束进程死掉"。**这个模型是错的**,而且几乎所有实现(`multiprocessing.Pool`、`concurrent.futures.ProcessPoolExecutor`、joblib 的 loky)都不是这样工作的。

```mermaid
sequenceDiagram
    participant P as 父进程
    participant Q as 任务队列
    participant W as Worker 1 长期存活
    P->>W: 启动 一次
    Note over W: 模块被重新 import 全局是全新的
    P->>Q: 投入任务 A
    Q->>W: 取任务 A
    W->>W: 写入模块级缓存
    W->>P: 返回 A 的结果
    P->>Q: 投入任务 B 属于另一次 run
    Q->>W: 取任务 B 复用同一个进程
    Note over W: 缓存还在 这里是坑一
    W->>P: 返回 B 的结果 可能用了 A 的陈旧数据
```

**正确的心智模型:进程池 = 长活 worker + 任务队列。** 从这一句可以**演绎**出下面两个坑,不需要死记。

### 2.4.2 坑一:worker 复用 → 全局缓存跨任务持久化

worker 进程活得比任务久,所以**模块级全局变量在任务之间存活**。本仓在 worker 里缓存了解析好的数据 bundle(避免每个任务都从父进程 pickle 一个几百 MB 的 panel 过来,也避免重复取数),这是对的优化;但它引入了陈旧风险:第二次 `run_queue` 复用了同一批 worker,而缓存里还是上一次 run 的 panel。

**解法:用 `run_id` 给缓存做命名空间**,缓存键从 `(market, requirements)` 变成 `(run_id, market, requirements)` —— `src/quant/experiment/alpha_queue.py:129`。新的 run 拿到新的 key,自然拿不到旧数据;旧条目随 worker 生命周期自然淘汰。

这个修法的一般形式值得背:**跨任务复用的缓存,键里必须包含"这批任务是谁"的标识**。同样的道理适用于连接池、模板缓存、编译缓存。

### 2.4.3 坑二:子进程不继承父进程全局

在 `spawn` 语义下(Windows 与 macOS 的默认,loky 也用类似语义),子进程是**全新解释器**:它重新 import 你的模块,所以模块级全局回到初始值。父进程在运行时往注册表里塞的东西,**子进程一无所知**。

本仓的因子库是一个运行期注册表(`_LIBRARY_REGISTRY` + `set_library_registry` —— `src/quant/alpha/library.py:338`)。父进程加载了一批 `FactorSpec` 之后再并行,子进程里注册表是空的,于是"找不到这个因子"——而且**只在 `n_jobs > 1` 时出现**,串行跑一切正常。

**解法:把注册表内容当作任务参数传下去,在 child 里重新 seed** —— `src/quant/experiment/alpha_queue.py:146`。

**注意这两个坑的方向是相反的**,这正是它值得讲的原因:坑一是"状态**不该**活下来却活下来了",坑二是"状态**该**活下来却没有"。同一个心智模型(长活 worker + 全新解释器)同时解释了两者。这种"一个模型解释两个相反现象"的答法,在面试里的分量远高于罗列两条注意事项。

### 2.4.4 由此派生的三类 bug

| bug 类 | 症状 | 根因 | 修法 |
| --- | --- | --- | --- |
| **陈旧状态** | 第二次跑结果不对,重启进程就好了 | worker 复用 + 模块级可变全局 | 缓存键带 run 标识;或在任务开头显式失效 |
| **不可 pickle 的闭包** | `PicklingError` 或 `AttributeError: Can't pickle local object` | 任务函数捕获了 lambda、局部函数、打开的文件句柄、数据库连接 | 任务函数做成模块级顶层函数,参数只传纯数据;资源在 worker 内**惰性建立** |
| **共享随机种子** | 并行的多个 worker 产生**完全相同**的随机序列,或结果不可复现 | fork 语义下 RNG 状态被复制;spawn 语义下各 worker 用不同熵源 → 两种都错,只是错法不同 | 把种子作为**显式参数**下发(`seed = base_seed + task_index`),永不依赖继承来的全局 RNG |

第三类在量化里尤其危险:如果每个 worker 跑同一份"随机"扰动,你的 bootstrap 置信区间会**假性收窄**——它会让一个没有 edge 的策略看起来显著。这是一个直接连到[第 10 章](10-statistics-honesty.md)的例子。

### 2.4.5 怎么**证明**并行没引入偏差

这是本节的收尾,也是最能体现工程成熟度的一问。答案不是"我检查过",是**把等价性变成断言**:

**"并行结果必须与串行 bit-identical,并且这条被测试钉住"** —— `src/quant/alpha/library.py:270`。

为什么是 bit-identical 而不是"近似相等"?因为一旦你允许 `atol`,你就必须回答"多大的差异是可接受的",而这个问题在多重检验记账里没有安全答案:并行调度顺序会改变 family 的计费顺序,进而改变每个候选付的 DSR 罚。所以本仓的选择是把**顺序**也钉死——结果按提交顺序而非完成顺序收集,让 `n_jobs>1` 与 `n_jobs=1` 在数值上完全不可区分。

面试答法(30 秒):"并行优化的验收标准不是'快了多少',是'结果没变'。我把串行与并行的输出做 bit-identical 断言并放进 CI——因为我的并行边界上挂着统计计费,任何顺序敏感都会静默改变判决。跑得快但判决变了,那不是优化,那是引入了一个不会报错的 bug。"

---

## 2.5 NumPy / pandas 的性能物理学

### 2.5.1 三条底层事实

1. **`ndarray` = 一个头 + 一段连续内存**。头里有 `shape`、`dtype`、`strides`。C order(行优先)按行连续,F order(列优先)按列连续。**沿着连续方向遍历命中 L1,垂直方向遍历每次都是 cache miss**——同样的算法可以差 5–10 倍。pandas 的 `DataFrame` 在列同质时倾向按列存,所以**按列做运算快,按行 `iterrows` 慢得离谱**。
2. **向量化快的原因有两条,而且第二条更大**:① SIMD(一条指令处理 4/8/16 个元素);② **单次 dispatch**——`a + b` 只穿越一次 Python→C 边界,循环在 C 里跑;而 Python 循环里每个元素都要付解释器开销(取指、类型检查、装箱)。一个纯 Python 循环每元素约 50–100 ns,向量化后约 1 ns 量级。**倍数主要来自消除解释器开销,不是来自 SIMD**——这个区分能立刻显出深度。
3. **view 与 copy 决定内存与正确性**。基础切片 `a[1:5]` 返回 **view**(共享缓冲区);花式索引 `a[[1,3,5]]` 与布尔索引返回 **copy**。改 view 会改到原数组,改 copy 不会。

### 2.5.2 `SettingWithCopyWarning` 的真实成因

它不是一个风格警告,是一个**"你的赋值可能丢失"**的警告。成因是**链式索引**:

```python
# 链式索引:两次 __getitem__,中间那个对象可能是 view 也可能是 copy
df[df["px"] > 0]["w"] = 1.0      # 布尔索引先产生 copy → 赋值写进临时对象,随即被丢弃

# 正确:单次 .loc 调用,pandas 知道你要就地赋值
df.loc[df["px"] > 0, "w"] = 1.0
```

关键在于 pandas 无法在编译期告诉你 `df[mask]` 返回的是 view 还是 copy——它取决于 dtype 是否同质、索引类型、以及内部块管理器的状态。**不可预测性本身就是这个 API 的缺陷**,所以规则很简单:**任何写操作只走一次 `.loc` / `.iloc`**。(pandas 3.0 的 Copy-on-Write 把语义统一成"永远像 copy",这个警告会消失——但链式赋值仍然是无效操作,只是从"有时生效"变成"永远不生效",反而更好。)

### 2.5.3 "慢在哪一层"诊断

这张图回答:一段 pandas 代码慢了,我按什么顺序排查——顺序很重要,因为上层的收益比下层大一个量级。

```mermaid
flowchart TD
    S["这段 pandas 代码慢"] --> L1{"热点里有 Python 循环 或 iterrows 或 apply 吗?"}
    L1 -->|有| F1["dispatch 层 改成向量化或 groupby agg 收益 10 到 100 倍"]
    L1 -->|没有| L2{"df.dtypes 里有 object 吗?"}
    L2 -->|有| F2["dtype 层 转 float64 或 category 或 pyarrow 字符串 收益 3 到 50 倍"]
    L2 -->|没有| L3{"是不是在按行遍历一个按列存的表 或频繁转置?"}
    L3 -->|是| F3["内存布局层 改成按列运算 收益 2 到 10 倍"]
    L3 -->|否| L4{"内存曲线是锯齿状 或循环里有 concat 吗?"}
    L4 -->|是| F4["复制层 传 view 合并链式操作 主要救内存"]
    L4 -->|否| F5["算法层 换算法或换数据结构"]
```

| 层 | 症状 | 定位方法 | 典型修法 | 典型收益 |
| --- | --- | --- | --- | --- |
| **dispatch 层** | 循环里调 pandas/NumPy,每次调用只处理少量数据 | `%timeit` 单次调用 × 调用次数 ≈ 总耗时 | 把循环推进向量化表达式;或先转成 `ndarray` 再循环 | 10–100× |
| **dtype 层** | `df.dtypes` 出现 `object` | `df.memory_usage(deep=True)` 异常大 | 转成 `float64` / `category` / pyarrow 字符串 | 3–50× |
| **内存布局层** | 沿"错误方向"遍历;频繁 `df.T` | 检查 `flags["C_CONTIGUOUS"]`;`iterrows` 出现在热点 | 改成按列运算;必要时 `np.ascontiguousarray` | 2–10× |
| **复制层** | 内存曲线锯齿状;函数里到处 `.copy()` | 内存剖析器;看峰值内存 vs 数据大小 | 传 view;链式操作合并;避免在循环里 `pd.concat` | 2–5×,主要救内存 |
| **算法层** | 上面四层都干净但还是慢 | 复杂度分析 | 换算法/换数据结构,见[第 3 章](03-algorithms.md) | 不定 |

### 2.5.4 `object` dtype 灾难与 groupby 的两条路

**`object` dtype 灾难**:一个 `object` 列是**指针数组**,每个元素是独立的 Python 对象。后果三连:① 没有 SIMD,每个元素都要走解释器;② 内存膨胀几倍;③ 遍历时每次解引用都可能 cache miss。字符串列、混入 `None` 的数值列、装了 `Decimal` 或 `datetime` 对象的列都是常见来源。**一个混进去的 `None` 能把整列从 `float64` 降级成 `object`,性能掉一个量级而没有任何报错**——用 `NaN` 而不是 `None`,或用可空的 `Float64` 扩展 dtype。

**`groupby.apply` vs `groupby.agg`**:

| | `agg` / `transform`(带内置名) | `apply`(带 Python 函数) |
| --- | --- | --- |
| 执行路径 | 分派到 Cython 内核,整组在 C 里算 | **每组调一次 Python 函数** |
| 组数敏感 | 不敏感 | 组数 × Python 调用开销,组多就崩 |
| 陷阱 | 无 | 历史上会对**第一组调用两次**(用于推断返回形状)——副作用函数会翻车 |
| 建议 | 优先 `agg("mean")` / `transform("sum")` 这种字符串形式 | 只在真的需要跨列自定义逻辑时用,并考虑先 `groupby` 再向量化 |

**量化场景的具体后果**:横截面标准化(每个交易日把因子值 z-score)如果写成 `groupby("date").apply(zscore)`,在 22 年 × 5500 只票的面板上会调用五千多次 Python 函数;写成 `(x - g.transform("mean")) / g.transform("std")` 则全在 C 里跑。这类改写在本仓的因子计算里是常规操作,细节见[第 9 章 · 研究基础设施](09-research-infra.md)。

---

## 2.6 C++ 的 20%

面 quant dev 必备。目标不是会写 C++,是**在被追问时给得出取舍**。

### 2.6.1 六条必须能展开的

| 主题 | 一句话 | 追问点与答法 |
| --- | --- | --- |
| **RAII 与所有权** | 资源的生命周期绑定到对象的生命周期,析构即释放 | "`unique_ptr` 零开销(就是个裸指针的包装);`shared_ptr` 有**原子**引用计数,拷贝要跨核同步,热路径上尽量别传。所有权应该在**设计**里明确,而不是靠 `shared_ptr` 兜底。" |
| **值语义与 move** | 移动是把资源指针搬走并把源置空,不是拷贝内存 | "返回大对象不用怕——有 RVO/NRVO 与移动构造。要小心的是**函数参数按值收再 move** 与**按 const 引用收**的取舍:前者对右值省一次拷贝,对左值多一次移动。" |
| **虚函数与去虚化** | 虚调用 = 一次间接跳转 + **阻断内联** | "代价的大头不是那次间接跳转(约几纳秒),是**它挡住了内联和后续优化**。热路径上的替代:CRTP 静态多态、`std::variant` + `visit`、或者干脆用 `final` 让编译器去虚化。" |
| **`std::vector` 增长** | 容量不足时分配新缓冲、移动全部元素、释放旧的 | "增长因子一般 1.5 或 2 → 摊还 O(1)。但**每次扩容都让所有迭代器和指针失效**,而且是一次不可预测的分配。热路径必须 `reserve`;更进一步的是自己管内存,见下。" |
| **cache line 与 false sharing** | cache line 是 64 字节;两个线程写同一条 line 上的不同变量,会互相打掉对方的缓存 | "症状是加了线程反而更慢,而且 profiler 上看不出锁竞争。修法:`alignas(64)` 把高频写的计数器隔开,或者干脆改成 per-thread 累加最后归并。" |
| **`std::atomic` 与内存序** | 三档:relaxed / acquire-release / seq_cst | 见下表 |

### 2.6.2 内存序三档:什么时候用哪一档

| 内存序 | 保证什么 | 典型场景 | 代价 |
| --- | --- | --- | --- |
| `relaxed` | 只保证这个变量本身的原子性,**不排序**其它内存访问 | 纯计数器、统计埋点、不参与同步的标志 | 在 x86 上几乎免费 |
| `acquire` / `release` | release 之前的写,对 acquire 之后的读可见——**一次单向握手** | **SPSC 环形缓冲区**:生产者写数据 → `release` 发布索引;消费者 `acquire` 读索引 → 读数据。行情分发的标准形态 | x86 上只是编译器屏障;ARM 上有真实指令 |
| `seq_cst`(默认) | 全局单一顺序,所有线程看到同样的先后 | 需要多个变量之间的全局顺序时;不确定就用它 | 需要全屏障;x86 上写侧要 `mfence` 或 `xchg`,明显更贵 |

**面试可背的一句**:"我默认写 `seq_cst`,因为它最难写错;只有在 profiler 指出这个原子操作是热点、并且我能论证单向可见性足够时,才降到 acquire-release。`relaxed` 我只用在不参与同步的计数器上。**优化内存序是最后一步,不是第一步**。"

### 2.6.3 低延迟热路径的禁令与它们的理由

| 禁令 | 理由(必须能说出来) |
| --- | --- |
| 禁 `new` / `malloc` | 分配器可能加锁、可能触发 `brk`/`mmap` 系统调用、耗时**长尾不可控**。低延迟关心的是 p99.9 不是均值 |
| 禁异常 | 正常路径零开销,但**抛出**路径要展开栈、查表,耗时几微秒且不可预测;而且它会让"最坏情况延迟"无法静态分析 |
| 禁虚函数(热路径) | 阻断内联;虚表指针还占对象头 8 字节,挤掉 cache line 里的有效负载 |
| 禁无界队列与动态容器 | 增长会分配;满了会阻塞。用固定容量环形缓冲,满了就明确丢弃并计数 |
| 禁热路径日志到磁盘 | syscall + 可能阻塞。改成写入无锁环形缓冲,由**另一个线程**落盘 |

### 2.6.4 order book 的内存自管:最高频编码题的加分项

手写 order book 是基金侧出现频率最高的编码题。基础版本(bids 降序 / asks 升序两个有序集合,同价按到达序,接口 = 加限价单 / 按 id 撤单 / 读盘口)见[第 3 章](03-algorithms.md)。这里给**面试官追问性能时的加分层**。

```mermaid
flowchart LR
    POOL["预分配 OrderNode 池 一段连续数组"] --> IDX["按 index 发放 index 就是句柄"]
    IDX --> USE["活跃订单挂在价位链表上"]
    USE -->|"撤单或成交"| FREE["节点归还 free list"]
    FREE -->|"下次分配 O 1 取出"| IDX
    USE --> INTR["intrusive 链接 prev next 就在节点内部"]
    INTR --> CL["节点与它的指针同处一个 cache line 一次载入就够"]
    ID["order id 到 index 的哈希表"] --> IDX
```

四条要点,每条都有明确理由:

1. **预分配节点池**:启动时一次性分配 N 个 `OrderNode` 的连续数组。运行期零 `new`,延迟长尾消失。
2. **按 index 发放而不是按指针**:index 可以是 32 位,比 64 位指针省一半;而且数组扩容/迁移时 index 依然有效。撤单接口拿 `order_id` 查哈希表得到 index。
3. **free list 复用**:被撤/成交的节点串成空闲链表(直接复用节点自己的 `next` 字段,不额外占内存),分配与回收都是 O(1)。
4. **intrusive 链接**:链表指针**长在节点内部**,而不是像 `std::list` 那样节点外面再包一层。收益是节点和它的前后指针在**同一个 cache line** 里,遍历价位队列时一次载入就拿到数据和下一跳;`std::list` 则是每跳一次一个独立分配,几乎必然 cache miss。

**必须一起说的那句**:"**top-of-book 必须 O(1)**——读最优买卖不允许搜索。最优档在 `add` 和 `cancel` 时**增量修正**:新单价格更优就直接更新指针;撤掉的正好是最优档且该价位空了,才需要往下退一档。这是这道题真正的考点,数据结构选型只是前置条件。"

---

## 2.7 JVM 速览(可跳过)

**跳过条件**:只面美国对冲基金与美国大厂的 C++/Python 岗 → 整节可跳。**不能跳的条件**:面国内大厂后端、或面用 Java 栈的部分基金/券商系统。

| 主题 | 你要能说的 |
| --- | --- |
| 内存区域 | 堆(新生代 Eden + 两个 Survivor / 老年代)、方法区(Metaspace,在**堆外**)、每线程的虚拟机栈与本地方法栈、程序计数器;`DirectByteBuffer` 走**堆外**内存,不受 GC 管但受 `MaxDirectMemorySize` 限 |
| 分代假设 | "绝大多数对象朝生夕死" → 新生代用复制算法(便宜),老年代用标记整理 |
| G1 | 把堆切成等大 region,按**回收收益**排序优先回收,可设停顿目标。吞吐与停顿的折中款,是当前默认 |
| ZGC / Shenandoah | 并发标记+并发转移(ZGC 用染色指针 + 读屏障),停顿可到亚毫秒且**与堆大小基本无关**;代价是吞吐损失和更高的内存占用 |
| STW 与交易系统 | 即使亚毫秒停顿,在微秒级的撮合链路上也是不可接受的抖动 → 要么绕开 JVM(C++),要么让稳态**零分配**:对象池 + 堆外环形缓冲 + 避免自动装箱,让 GC 根本没东西可回收 |
| 国内八股的接法 | 被问"JVM 调优"时不要背参数表,答**方法论**:先量(GC 日志/`jstat`/停顿分布)→ 定位是分配速率高还是老年代涨 → 再决定是改代码还是换 collector。见[第 11 章 · 生产工程与可靠性](11-production-engineering.md)的排障方法论 |

**一句话对比 Python 与 JVM 的回收模型**(常见的横向问题):"CPython 是引用计数为主,回收时机确定但有 GIL;JVM 是纯追踪式 GC,吞吐高、可并行,但回收时机不确定、会 STW。所以 Python 的内存问题多是'还有人引用着',JVM 的内存问题多是'停顿太长'——诊断方向完全不同。"

---

## 2.8 类型系统作为工程杠杆

### 2.8.1 mypy strict 的真实收益

收益不是"少写几个类型 bug",是**让接口变更的爆炸半径变得可见**。本仓 `mypy src` 在 strict 下必须绿,收工前与 CI 都跑。具体兑现在三处:

- **改一个 ABC 的签名**,所有实现方立刻报错——`DataSource` 有 13 个实现、`PortfolioStrategy` 有 9 个,靠人工 grep 一定会漏。
- **`Optional` 被强制处理**:数据管线里"这只票这天没有 bar"是常态,strict 模式逼你在**每个**分叉点显式决定是跳过还是补 NaN,而不是让 `None` 一路飘到下游变成 `TypeError`。
- **重构时的机械安全性**:改名、拆包、下沉模块(比如把 `purged_embargo_split` 下沉到 `src/quant/core/research.py:20` 以打破 backtest↔experiment 的循环)可以靠类型检查器兜底。

代价要诚实说:strict 让"快速试一下"变慢,而且第三方库缺 stub 时要写 `type: ignore` 或补 stub。**取舍陈述**:"在会被复用的 `src/` 里我开 strict;一次性探针脚本我不开。类型的收益与代码的存活时间成正比。"

### 2.8.2 `Protocol` vs ABC:什么时候用哪个

这是本节最容易被追问的一题,而本仓**两者都用**,所以有真实取舍可讲。

| | `Protocol`(结构化子类型 / 鸭子类型的静态版) | ABC(名义子类型) |
| --- | --- | --- |
| 判定方式 | **形状匹配就算**,实现方不需要知道 Protocol 存在 | 必须**显式继承** |
| 适合什么 | 你**不拥有**实现方(第三方类、已存在的类、测试替身);想避免继承耦合 | 你**拥有**实现方;想提供默认实现或 Template Method;想在注册时做 `isinstance` 校验 |
| 能不能给默认实现 | 可以但别扭(会诱导继承,失去结构化的意义) | 这正是它的强项 |
| 本仓实例 | `BarStore` 是纯 Protocol,5 个 adapter 无一继承它 —— `src/quant/data/storage/base.py:22`;`UniversePanel` —— `src/quant/data/panel.py:27`;`BacktestEngine` —— `src/quant/backtest/engine.py:28`;`CostModel` —— `src/quant/backtest/costs.py:38` | `DataSource` —— `src/quant/data/base.py:16`;`Factor` —— `src/quant/alpha/base.py:10`;`BaseBroker` —— `src/quant/broker/base.py:15` |

**为什么本仓这样分**,一句话答法:

> "存储和引擎是**端口**——我要能塞进 DuckDB、CSV、内存假实现,甚至测试里临时写一个只有三个方法的对象,所以用 `Protocol`,实现方连 import 都不需要。数据源和 broker 是**扩展点**——我拥有它们,而且我想给默认实现:`DataSource.supports()` 默认返回 True(`src/quant/data/base.py:16`),`BaseBroker` 给了 `supports/modify/market_buy` 等一整套默认(`src/quant/broker/base.py:15`),`Factor.__call__` 是 Template Method 包着唯一的抽象方法 `compute`(`src/quant/alpha/base.py:18`)。默认实现是 ABC 的理由,不是 Protocol 的。"

再加一条能显出经验的补充:**`Protocol` 让"我不拥有的类"也能满足接口,代价是错误信息更难读**——形状不匹配时报的是"缺少某个方法",而不是"你没继承某个基类"。所以在实现方数量多、且都在自己仓里时,ABC 的可诊断性更好。

### 2.8.3 `NewType` 品牌类型:让非法状态不可表示

`int` 是 `int`,但**"诚实的搜索次数"不是随便一个 int**。本仓把它做成品牌类型:

- `HonestTrials = NewType(...)`,**只能由 `charge_batch` 从 batch size 铸造** —— `src/quant/experiment/battery.py:14`。你不能随手写 `n_trials = 1` 蒙混过关,因为那个位置要的是 `HonestTrials` 而不是 `int`。运行期零开销(`NewType` 在运行期就是恒等函数),约束完全发生在类型检查器里。
- 同一处的另一招:`CrossSectionalResult.realized_beta` 是**无默认值、无 `None`** 的必填字段 —— `src/quant/experiment/battery.py:16`。这是把一条血泪教训编码进类型:横截面多空的 Sharpe 必须与实现 beta 一起上报,否则会重演"三个异象都死了"的误判(那次的真因是实现 beta 有 −0.27 到 −0.49,每年拖累 3.8%–6.9%)。**忘记报 beta** 从"应该避免"变成"构造不出来"。
- 更强的一档是**密封构造器**:`Confirmed` / `DryRunReady` 只能由闸链铸造,构造器需要一个模块私有的 sentinel —— `src/quant/experiment/_battery_seal.py:16`。而且 `.importlinter` 里有一条 protected 契约,规定 `quant.experiment._battery_seal` 只许被 `quant.experiment.battery` 导入(`.importlinter:63`)。**类型约束 + 架构契约双保险**。

**这三级的通用命题**(可直接背):"类型系统的最高用法不是抓错误,是**把非法状态设计成不可构造**。第一级是品牌类型(`NewType`),第二级是必填字段(没有默认值就没法忘),第三级是密封构造器(只有特定代码路径能造出这个值)。三级都不花运行期成本,而且它们抓到的是**审查会漏掉的那类错误**——不是写错了,是忘了写。"

设计层面的展开见[第 6 章 · 设计模式与抽象工艺](06-design-patterns.md)与[第 7 章 · 领域建模与架构治理](07-domain-modeling.md)。

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| 延迟数字与量级换算 | ●● | ●●● | 五个锚点数字 + 能反推"每条消息 100 ns 预算" |
| CPython 对象模型与 GC | ●● | ●●● | 引用计数为主 + 分代只打破循环;`__slots__` 的收益与代价 |
| list/dict/set 真实布局 | ●● | ●●● | compact dict 让保序成为布局副作用;`insert(0,x)` 是 memmove |
| GIL 与并发三选一 | ●● | ●●● | 三条路 + 第三条(C 扩展内释放 GIL)是区分度所在 |
| asyncio 机制与成本 | ●● | ●●● | `await` 是唯一交错点;一个同步阻塞调用冻结整个 loop |
| **进程池心智模型与两个坑** | ● | ●●● | 长活 worker + 任务队列;两个方向相反的坑用同一模型解释 |
| 并行等价性怎么证明 | ● | ●●● | bit-identical 断言进 CI;为什么不能用 `atol` |
| NumPy/pandas 性能物理 | ● | ●●● | 向量化收益主要来自消除 dispatch 而非 SIMD;四层诊断表 |
| `SettingWithCopyWarning` | ● | ●● | 链式索引 → 写进临时对象;单次 `.loc` |
| C++ RAII/move/vtable | — | ●●● | 每条都要给代价数字或阻断优化的机理 |
| cache line 与 false sharing | ● | ●●● | 64 字节;症状是加线程反而更慢且看不到锁竞争 |
| `std::atomic` 内存序 | — | ●●● | 三档各自的场景;默认 seq_cst,降档要有 profiler 依据 |
| order book 内存自管 | — | ●●● | 池 + index + free list + intrusive;top-of-book O(1) |
| JVM 内存与 GC | ●(国内大厂 ●●●) | ● | 分代 + G1/ZGC 取舍 + 为什么低延迟绕开 JVM |
| `Protocol` vs ABC | ●● | ●● | 拥有权与默认实现两条判据,配本仓两侧实例 |
| `NewType` / 非法状态不可表示 | ● | ●● | 三级:品牌类型 → 必填字段 → 密封构造器 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| CPU-bound 并行:`Parallel(n_jobs, backend="loky")` | `src/quant/experiment/alpha_queue.py:205` |
| `n_jobs == 1` 走进程内共享 bundle 缓存 | `src/quant/experiment/alpha_queue.py:202` |
| 坑一:worker 复用 → 用 `run_id` 给缓存做命名空间 | `src/quant/experiment/alpha_queue.py:129` |
| 坑二:子进程不继承父全局 → child 重新 seed 注册表 | `src/quant/experiment/alpha_queue.py:146` |
| 因子库运行期注册表 `set_library_registry` | `src/quant/alpha/library.py:338` |
| 并行与串行 bit-identical 由测试钉住 | `src/quant/alpha/library.py:270` |
| IO-bound 用 `ThreadPoolExecutor`(vendor 归档) | `scripts/eodhd_archive.py:322` |
| 全仓唯一的 async 面 `stream_bars` | `src/quant/data/base.py:38` |
| `DataSource` ABC(默认 `supports` + 抽象 `fetch_bars`) | `src/quant/data/base.py:16` |
| `Factor` ABC + `__call__` 作为 Template Method | `src/quant/alpha/base.py:10`、`src/quant/alpha/base.py:18` |
| `BaseBroker` ABC(大量默认实现) | `src/quant/broker/base.py:15` |
| `BarStore` 是纯 `Protocol`(5 个 adapter 不继承) | `src/quant/data/storage/base.py:22` |
| `BacktestEngine` / `CostModel` Protocol | `src/quant/backtest/engine.py:28`、`src/quant/backtest/costs.py:38` |
| `HonestTrials` 品牌类型 / `realized_beta` 必填 | `src/quant/experiment/battery.py:14`、`src/quant/experiment/battery.py:16` |
| 密封构造器(伪造 PASS 不可构造) | `src/quant/experiment/_battery_seal.py:16` |
| `lru_cache`:`settings()` / `market_config` / 交易日历 | `src/quant/config.py:92`、`src/quant/config.py:104`、`src/quant/core/clock.py:91` |
| `cached_property` 惰性加载大 npz 矩阵 | `src/quant/data/sources/npz_matrix_src.py:37` |
| 下沉到 `core.research` 打破循环依赖 | `src/quant/core/research.py:20` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| "Python 有 GIL,那多线程还有什么用?" | "有三种情况。IO-bound 有用,因为线程等 IO 时不持 GIL。CPU-bound 且热点在 C 扩展里也有用,NumPy 的大矩阵运算在释放 GIL 的 C 代码里跑。只有'纯 Python 的 CPU-bound'才必须换多进程。我的因子闸属于第三种,用的是 loky 进程池。" |
| "你在多进程上踩过什么坑?" | "两个方向相反的坑,根源是同一个:**进程池不是 fork-per-task,是长活 worker + 任务队列**。坑一,worker 被复用,我的模块级 bundle 缓存跨 run 存活,第二次跑会拿到上一次的面板——修法是把 `run_id` 放进缓存键。坑二,子进程不继承父进程全局,运行期注册的因子在 worker 里查不到,而且只在 `n_jobs>1` 时复现——修法是把注册表当参数下发、在 child 重新 seed。" |
| "怎么确认你的并行优化没改变结果?" | "把等价性写成断言:并行输出与串行输出 **bit-identical**,并进 CI。不用 `atol` 是因为我的并行边界上挂着多重检验计费,调度顺序会改变每个候选付的统计罚——数值上'差不多'在这里等于判决被静默改写。" |
| "`list.insert(0, x)` 为什么慢?" | "`list` 是**指针数组**,头部插入要把后面 n 个指针整体 `memmove` 一格,O(n)。要两端 O(1) 就用 `deque`,它是分块双向链表。顺便,`dict` 的保序也是布局决定的——compact dict 遍历的是那个按插入序追加的稠密数组,3.6 是实现细节、3.7 才写进规范。" |
| "pandas 慢,你怎么查?" | "按四层排查:dispatch 层(循环里调 pandas,每次只处理几行)、dtype 层(有没有 `object` 列)、内存布局层(是不是在按行遍历一个按列存的表)、复制层(是不是循环里 `concat`)。八成的问题在前两层,而且第一层的收益通常是 10 到 100 倍——向量化的主要收益来自消除解释器 dispatch,SIMD 是次要的。" |
| "低延迟 C++ 为什么禁 `new` 和异常?" | "都是为了**长尾**。分配器可能加锁、可能触发系统调用,耗时不可预测;异常在正常路径零开销但抛出时要展开栈,让最坏情况无法静态分析。低延迟看 p99.9 不看均值。所以 order book 我会预分配节点池、按 index 发放、释放挂 free list、用 intrusive 链接让节点和它的前后指针同处一个 cache line。" |
| "`Protocol` 和 ABC 你怎么选?" | "两条判据:**我拥不拥有实现方**,以及**要不要给默认实现**。存储层我用 `Protocol`,因为我要能塞进任意假实现、连 import 都不需要;数据源和 broker 我用 ABC,因为我拥有它们而且要给一整套默认实现和 Template Method。硬套一种的代价:全用 ABC 会逼第三方继承你,全用 Protocol 会失去默认实现和注册期校验。" |
