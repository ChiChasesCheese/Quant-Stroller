"""survivorship 判据在按日历填充的档案上不携带信息(qs-g8ml)。

这张票是 qs-ge8a **被撤回之后**留下的东西 —— 那条主张说「A股宇宙有幸存者偏差」,证据是
「随机抽 400 只,400 只都还在交易」。证据本身是真的,结论是假的:fornax 的 cn_stock 档案把
**每个**价格文件填充到完整日历(一律 5,215 行,退市之后是纯 NaN),所以「最后一根 bar 的
日期」在每只票上都一样,**与它死没死无关**。

`audit_universe` 的 survivorship 判据用的正是这个量:

    ends = {s: pd.to_datetime(df["ts"]).max() ...}
    early_enders = [s for s, e in ends.items() if (latest - e).days > 365]
    if not early_enders: -> WARN "universe likely excludes delisted/dead names"

于是在填充档案上它**恒为 WARN**,而 `cn_panel` 实际上是无幸存者偏差的(取"曾经在指数里的
所有名字")。一个恒亮的检查不携带信息:它既不能证明有偏,也不能证明无偏,而它的长期存在
会训练读者忽略它 —— 这比没有检查更糟。

本探针把那条教训做成可执行的:**同一批标的、同一个退市名**,只改档案是否填充,判据就翻面。
这正好说明它量的是填充策略,不是宇宙构成。

**已修复(2026-08-02)**:判据从「最后一根 bar 的日期」改成 `_last_traded_ts` ——
「最后一根**真正成交过**的 bar」(volume 缺失时回落到 close;两列都无则该票不携带信息,
排除而不是以"最后一行日期"混进统计)。填充档案上从此也分得清「2019 年就死了」和「还活着」。

修好之后,下面那条「同一批标的、只换存法」的对照**仍然通过** —— 但含义变了:它现在证明的
是判据**不再随存储格式翻面**,而不是它会翻。xfail 标记随之摘除。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.audit import Severity
from quant.data.quality import audit_universe

_SESSIONS = pd.date_range("2015-01-01", "2024-12-31", freq="B", tz="UTC")
_DIED = pd.Timestamp("2019-06-28", tz="UTC")


def _bars(ts: pd.DatetimeIndex, *, dead_after: pd.Timestamp | None = None) -> pd.DataFrame:
    """一只票的 bars;``dead_after`` 之后价量全 NaN(= 已退市但仍被填充到完整日历)。"""
    df = pd.DataFrame(
        {
            "ts": ts,
            "open": 10.0,
            "high": 10.5,
            "low": 9.5,
            "close": 10.0,
            "volume": 1_000_000.0,
        }
    )
    if dead_after is not None:
        after = df["ts"] > dead_after
        df.loc[after, ["open", "high", "low", "close", "volume"]] = np.nan
    return df


def _universe(*, padded: bool) -> dict[str, pd.DataFrame]:
    """五只活票 + 一只 2019 年退市的票。

    ``padded=True`` 复刻 fornax cn_stock 的档案形状(退市后按日历填 NaN);
    ``padded=False`` 是同一个宇宙的截断存法。**成分完全相同**,只有存法不同。
    """
    frames = {f"cn.stock.LIVE{i}": _bars(_SESSIONS) for i in range(5)}
    frames["cn.stock.DEAD1"] = (
        _bars(_SESSIONS, dead_after=_DIED) if padded else _bars(_SESSIONS[_SESSIONS <= _DIED])
    )
    return frames


def _survivorship(frames: dict[str, pd.DataFrame]) -> tuple[str, dict[str, object]]:
    _reports, universe = audit_universe(frames)
    check = next(c for c in universe if c.name == "survivorship")
    return check.severity.value, dict(check.detail)


def test_a_delisted_name_is_recognised_even_in_a_padded_archive() -> None:
    """核心契约:判据要回答「这个宇宙里有没有死掉的名字」,而不是「档案怎么存的」。"""
    severity, _detail = _survivorship(_universe(padded=True))

    assert severity == Severity.OK.value


def test_the_very_same_universe_passes_when_stored_truncated_positive_control() -> None:
    """阳性对照 —— 这条**就是**这张票的论证本身。

    成分一模一样(同样五只活票 + 同一只 2019 年退的票),只把存法从「填充」换成「截断」。
    修复前判据会因此从 WARN 翻成 OK —— 一个会随存储格式翻面的判据,量的不是它自称在量的
    东西。修复后两种存法给出**同一个**答案,这条与上面那条一起把这件事钉死。
    """
    severity, detail = _survivorship(_universe(padded=False))

    assert severity == Severity.OK.value
    assert detail["early_enders"] == ["cn.stock.DEAD1"]


def test_a_genuinely_survivorship_biased_universe_still_warns_positive_control() -> None:
    """第二个阳性对照:检测器本身没坏 —— 真的全员存活时它**确实**会响。

    没有这一条,上面那条红可能只是因为这个检查永远返回 WARN(那样它连"翻面"都做不到),
    探针就在量别的东西 —— qs-ge8a 的教训。
    """
    severity, _detail = _survivorship({f"cn.stock.LIVE{i}": _bars(_SESSIONS) for i in range(6)})

    assert severity == Severity.WARN.value


def test_the_dead_name_is_really_dead_in_the_padded_archive_positive_control() -> None:
    """第三个阳性对照:填充版里那只票**确实**死了 —— 死后没有任何一根有量的 bar。

    这钉住了修法的可行性:信息还在档案里(在 volume 上),只是判据没去看它。
    """
    padded = _universe(padded=True)["cn.stock.DEAD1"]
    after_death = padded[padded["ts"] > _DIED]

    assert len(after_death) > 0  # 行还在(被填充了)
    assert after_death["volume"].notna().sum() == 0  # 但没有一根是活的
    assert padded["ts"].max() == _SESSIONS.max()  # ...而"最后一根的日期"看不出这件事
