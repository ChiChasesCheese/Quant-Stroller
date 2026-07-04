# Qlib

**官网**: https://qlib.readthedocs.io/  (Microsoft Research)
**角色**: AI 量化研究平台 —— 因子表达式引擎 + Alpha158/360 因子库 + ML 模型 zoo。

## 集成方式(2026-07-04 起)

**已落地为独立隔离环境 `qlib_lab/`**(自带 `pyproject.toml` + `uv.lock`),不是主环境的
extra。主环境永不安装 pyqlib(它拖 mlflow/gym/cvxpy/pymongo/jupyter 全家桶);耦合单向:
lab 以 editable 方式依赖 `quant`(数据读取 + `quant.vault` 持久化),`src/quant` 零 qlib import。

```bash
cd qlib_lab && uv sync --extra dev          # 独立 venv
uv run qlab stage-baseline --staging .staging/us_dev        # 承诺基线 -> staging CSV
uv run qlab dump --csv-dir .staging/us_dev --qlib-dir .qlib_data/us_dev   # -> .bin bundle
uv run qlab mine --recipe configs/us_dev25_demo.yaml --qlib-dir .qlib_data/us_dev
uv run qlab list                            # vault 里已挖到的因子
```

设计 spec: `docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md`。
fornax 一键配置: `scripts/fornax_qlib_setup`;远程执行: `scripts/fornax-qlab '<cmd>'`。

## 为什么选

- **表达式引擎**:`Ref($close,20)/$close-1` 声明式定义因子,recipe(yaml)即挖矿单元
- **Alpha158 / Alpha360**:预置上百个经典价量因子(`quant.alpha.systematic` 借了它的设计)
- 内置 LightGBM、CatBoost、Transformer、LSTM 等训练管线(P2 接入)
- MLflow Recorder 跑批记录(lab 内部细节;正式产物进 `quant.vault`)

## 关键点(实测 2026-07-04)

- **pyqlib 0.9.7 兼容 py3.11 + numpy 2.4 + pandas 2.3**(dump_bin → 表达式引擎 →
  Alpha158 → LGBModel → Recorder 全链路验证通过,无需降级 pin)
- **wheel 不带 `scripts/dump_bin.py`** → 已 vendor 到 `qlib_lab/src/qlab/vendored/`(MIT)
- **MLflow 3.x 文件后端要 `MLFLOW_ALLOW_FILE_STORE=true`**(CI / fornax 脚本已设)
- **数据契约**:staging CSV `date,open,high,low,close,volume,factor`,价格已复权、
  `factor=1.0`(qlib 语义 factor=adj/raw,1.0 即"已复权",与 `cn_stock_src` 同约定)
- **不绑死**:只借表达式引擎/因子库/模型 zoo;数据层是我们的 export,回测/门禁走
  `run_experiment`(qlib proposes, our gates dispose)
- **License**:MIT,商用放心

## 旧的 `[qlib]` extra

主 `pyproject.toml` 里的 `qlib` optional group 保留不删(增量原则),但支持路径是
`qlib_lab/`;不要 `uv sync --extra qlib` 把 qlib 拉进主环境。
