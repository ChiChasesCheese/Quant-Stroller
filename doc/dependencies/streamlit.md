# Streamlit + Plotly

**官网**: https://streamlit.io/ · https://plotly.com/python/
**角色**: 几十行代码生成交互式数据面板。

## 为什么选

- **Streamlit**:Python 函数 = UI 组件,改一行刷一下页面,开发速度比 Dash / Flask 快得多
- **Plotly**:交互式图表(缩放、hover、tooltip),远比 matplotlib 适合 Dashboard
- 两者结合是量化 dashboard 的主流选择

## 用在哪

**`src/quant/app/dashboard.py`** —— 展示:
- 持仓(`positions` 表)
- 账户(`account` 卡片)
- 近 N 根 bar(折线图)
- 信号(最近的 entries / exits)
- PnL 曲线(equity curve)

运行:

```bash
uv run streamlit run src/quant/app/dashboard.py
```

浏览器自动打开 `http://localhost:8501`。

## 关键点

- **缓存**:`@st.cache_data` 把重复查询缓存,避免每次刷新都打 DuckDB
- **Sidebar 选项**:`st.sidebar.selectbox("Symbol", symbols)` 做交互选择
- **属于 `[app]` 可选组**:`uv sync --extra app`
- **Plotly 和 Streamlit 融合**:`st.plotly_chart(fig, use_container_width=True)`
- **生产部署**:Streamlit Cloud / Docker 都可以;多用户时要前面挂反代 + auth
