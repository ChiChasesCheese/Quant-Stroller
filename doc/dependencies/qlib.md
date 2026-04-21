# Qlib

**官网**: https://qlib.readthedocs.io/  (Microsoft Research)
**角色**: AI 量化研究平台 —— 因子库 + 机器学习模型 + 数据集。

## 为什么选

- **Alpha158 / Alpha360**:预置上百个经典价量因子,免自写
- 内置 LightGBM、CatBoost、Transformer、LSTM 等训练管线
- 有完整的数据集(CSI300 / CSI500 / S&P500)下载脚本
- 社区验证过的 ML 基线,适合快速 benchmark

## 用在哪

**当前未纳入硬依赖**,挂在 `[qlib]` 可选组。使用场景:

```bash
uv sync --extra qlib
```

然后在 `src/quant/alpha/qlib_adapter.py`(已占位)里把 Qlib 的因子输出适配到我们的 `Factor` ABC。

## 关键点

- **不绑死**:Qlib 的大模型训练闭环对架构侵入大,我们只借它的因子库,不引入它的数据层 / 实盘层
- **对加密支持弱**:主要是 A 股 + 美股场景
- **数据要单独下**:`python -m qlib.run.get_data qlib_data --target_dir ~/.qlib/qlib_data/us_data --region us`
- **License**:MIT,商用放心
