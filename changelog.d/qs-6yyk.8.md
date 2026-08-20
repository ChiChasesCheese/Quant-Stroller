## 2026-08-16 · 配置收口:删 Settings 7 个零读者字段 + CN_DATASET/FORNAX_DATASET 统一走 cn_ashare(qs-6yyk.8,[#688](https://github.com/ChiChasesCheese/Quant-Stroller/pull/688))

- **变更**:`rg -w` 审计确认 `Settings` 23 字段里 `binance_api_key/secret/testnet`、
  `polygon_api_key`、`tushare_token`、`pmdata_api_key`、`quant_log_level` 共 7 个字段读者数为
  0(`pmdata_api_key` 唯一读者 `scripts/pmdata_archive.py` 改直读
  `os.environ.get("PMDATA_API_KEY")`),从 `Settings` 与 `.env.example` 删除。
- **变更**:`CN_DATASET`/`FORNAX_DATASET` 此前各有 3 处独立 `os.environ.get` 读取
  (`cn_ashare.py` 正典 + `sources/cn_stock_src.py`/`sources/spliced_cn_src.py` +
  `data/crossasset.py`/`data/options/provider.py`)。统一改调
  `cn_ashare.cn_root()`/`cn_archive_root()`;`crossasset.py` 原模块级 `DS` 常量(import 时读一次、
  不可 monkeypatch)改成按调用求值的函数调用。
- **新增**:`tests/architecture/test_env_reads_whitelist.py` —— ast 扫描全仓 `os.environ` 字面量
  读取,兜住 `Settings` 之外剩余的 10 个数据面 env 键(`QUANT_RAW_ROOT`/`QUANT_LAKE`/
  `QUANT_WAREHOUSE_INVENTORY`/`QUANT_YT_*`/`QUANT_REPO_ROOT`/`BD_BIN`/`DOCSGOV_PR_NUMBER`/
  `CN_DATASET`/`FORNAX_DATASET`),新增裸 env 读会在这里先报红;白名单登记在
  `quant/config.py` 模块 docstring。
- **探针**(ADR-0012):`tests/probes/test_qs_6yyk_8.py`。
