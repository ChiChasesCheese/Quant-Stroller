# .githooks —— 本地闸,以及它为什么会悄悄不生效

## 布局

```
.githooks/
├── pre-commit      分发器(shim):只决定「钩子体从哪棵工作树读」
├── pre-push        同上
├── hooks.d/
│   ├── pre-commit  真正的钩子体:ruff / mypy / mkdocs --strict
│   └── pre-push    真正的钩子体:docsgov / quant.probes / resolve_market_configs
└── doctor.sh       `sh .githooks/doctor.sh` —— 体检这条链
```

## 安装(每个 clone 一次)

```sh
git config core.hooksPath .githooks     # 注意是**相对值**
```

**相对值这件事是判据,不是风格。** 实测(qs-indz):

| `core.hooksPath` | worktree 里跑的是谁的钩子 |
| --- | --- |
| `.githooks`(相对) | **本工作树自己的** ✔ |
| `/abs/path/.githooks`(绝对) | 那个 checkout **当前停在哪个 commit** 上的那份 ✘ |

`core.hooksPath` 是**仓级**配置,被所有 worktree 共享。存成绝对路径时它记的是**某一个
checkout 的工作树路径**,而主 checkout 长期不在 main 上(它是人在用的工作副本)。
净效果:**ADR-0012 最早的拦截点对每一个 worktree worker 都是死的** —— qs-indz 实测,
主 checkout 的 pre-push 是 52 行(docsgov + resolve),main 上是 59 行
(docsgov + **probes** + resolve),probes 那道闸压根没跑。

代价是量过的:supervisor 自己立了 qs-zn6a(P1 bug)却没写探针,**本地 pre-push 全绿推了
上去**;qs-e1nu.34/.35 同样,红只在 CI 才出现,并因此继承性阻塞了同期五个 PR。fornax 的
self-hosted runner 只有 4 个且经常排队 —— 闸的价值在于**尽早**响。

## 分发器是给「改不动别人机器上的配置」准备的兜底

仓这一侧改不了操作者的 `git config`,所以 `pre-commit` / `pre-push` 做成了**自举分发器**:
用 `git rev-parse --show-toplevel` 问出「这次操作发生在哪棵工作树」,再 exec 那棵树的
`hooks.d/<hook>`。**钩子跟被推送的代码走,不跟某个 checkout 走。**

它救得了绝对路径那种情况(前提:那个 checkout 里已经有分发器),救不了下面这种。

## 救不了的那一种:一份**拷贝**

第三方集成可能把 `.githooks/*` **复制**到别处再把 `core.hooksPath` 指过去。实测:
`bd hooks install` 就是这么做的 —— `.beads/hooks/pre-commit` 是 `.githooks/pre-commit`
的逐字节副本 + 一段 beads 自己的块,`core.hooksPath` 指向 `.beads/hooks`。

那是一个**安装当时的快照**:此后 `.githooks/` 的任何演进(包括后来加上的 ADR-0012 探针闸)
它都看不见,而它长得和「配好了」一模一样。分发器救不了它,因为 git 根本不会读到 `.githooks`。

**所以定期跑一次体检**:

```sh
sh .githooks/doctor.sh
```

它逐条回答:hooksPath 是相对还是绝对、每个钩子文件是否可执行(不可执行 git 会**静默跳过**)、
以及它究竟是分发器还是一份拷贝。退出码非零 = 你的本地闸没在守你以为它在守的东西。
