"""Data access for the web tier — cached, offline, committed baseline.

For sub-project A the data root is always the committed ``market_data/`` baseline
(synced to fornax via ``git push``, never read from ``~/dataset``). The lru_cache
replaces Streamlit's ``@st.cache_data``; a root/config seam is the forward-looking
hook for sub-project B's live fornax data.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd


@lru_cache(maxsize=1)
def get_baseline() -> dict[str, pd.DataFrame]:
    """Load the committed US-stock panels once per process (close/open/volume)."""
    from quant.data.baseline import load_us_stock_panels

    return load_us_stock_panels()
