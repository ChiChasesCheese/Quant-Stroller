# pandas & numpy

**官网**: https://pandas.pydata.org/ · https://numpy.org/
**角色**: 时序数据的基石。

## 为什么选

- 没有替代品:量化 Python 生态(yfinance / ccxt / backtrader / vectorbt)全用 pandas DataFrame 传递数据
- numpy 是底层数组,pandas 是带 index 的 DataFrame/Series,两者不可分割

## 用在哪

几乎所有层:
- `DataSource.fetch_bars()` 返回 DataFrame
- `Factor.compute(bars)` 返回 Series
- `Strategy.generate_signals()` 返回 DataFrame
- `DuckDBStore.read_bars()` 返回 DataFrame

## 本仓库版本锁定

```toml
"pandas>=2.2"
"numpy>=1.26,<2.0"     # numpy 2.x 与 backtrader/vectorbt 有兼容问题
```

**不要升级 numpy 到 2.x**,会把 backtrader 和 vectorbt 打挂。

## 关键点(项目约定)

- **所有 bars DataFrame 列名固定**:`["ts", "open", "high", "low", "close", "volume"]`
- **`ts` 列必须带时区**,统一 UTC(`df["ts"].dt.tz is not None`)
- **排序 + 去重**:`.sort_values("ts").drop_duplicates("ts")`
- **yfinance 多级列头要压平**:`df.columns = df.columns.get_level_values(0)` 之类
