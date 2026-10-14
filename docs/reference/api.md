# API reference(自动生成)

本页由 [mkdocstrings](https://mkdocstrings.github.io/) 直接从源码 docstring 生成(griffe 静态
分析,构建时不 import 任何 `quant` 模块)——**源码即文档,永不漂移**。只收录最常被外部调用的
接缝:四大扩展点 ABC、实验入口 `run_experiment`、报表模块 `quant.reports`。手写的深度 API 文档
(设计意图、参数取舍)仍在 [实验框架 API](experiment-framework.md) 等专页。

## 四大扩展点(ABC)

换一个实现、不动上层——详见 [四大扩展点逐个剖析](../architecture/seams.md)。

### DataSource

::: quant.data.base.DataSource

### Factor

::: quant.alpha.base.Factor

### Strategy

::: quant.strategy.base.Strategy

### BaseBroker

::: quant.broker.base.BaseBroker

## 实验入口

### run_experiment

::: quant.experiment.harness.run_experiment

## 报表模块(quant.reports)

CLI 与 web 后端(`quant.web`)共用的 UI 无关报表函数(A 轮从旧 `app.views` 迁来,原模块已删;
曾共用本层的 Streamlit 看板已于 qs-6yyk.6 退役)。

::: quant.reports
    options:
      members: [factor_lab, ensemble_lab]

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** mkdocstrings 从源码生成;手写深度见实验框架页
