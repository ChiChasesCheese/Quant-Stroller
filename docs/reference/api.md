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

Streamlit、CLI 与 web 后端共用的 UI 无关报表函数(A 轮从旧 `app.views` 迁来,原模块已删)。

::: quant.reports
    options:
      members: [factor_lab, ensemble_lab]
