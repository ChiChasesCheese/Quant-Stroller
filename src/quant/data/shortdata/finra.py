"""FINRA 双轨空头数据:URL/解析/归一化/幂等归档计划/加载(schema-on-read)。

纯函数(解析/归一化/计划)与薄网络层(fetch_*)分离 — 测试零网络。
raw 纪律:归档 vendor-verbatim 文本;规范列名/派生列(publication_date)在读取时加。
"""

from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

REGSHO_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt"

_REGSHO_RENAME = {
    "Date": "date",
    "Symbol": "symbol",
    "ShortVolume": "short_volume",
    "ShortExemptVolume": "short_exempt_volume",
    "TotalVolume": "total_volume",
    "Market": "market",
}


def regsho_url(day: date) -> str:
    """Reg SHO 日度 CNMS 文件的 CDN URL(pipe 分隔文本,当日盘后发布)。"""
    return REGSHO_URL.format(ymd=day.strftime("%Y%m%d"))


_SI_RENAME = {
    "symbolCode": "symbol",
    "settlementDate": "settlement_date",
    "issueName": "issue_name",
    "issuerServicesGroupExchangeCode": "exchange_code",
    "marketClassCode": "market_class",
    "currentShortPositionQuantity": "short_interest",
    "previousShortPositionQuantity": "prev_short_interest",
    "changePercent": "change_pct",
    "changePreviousNumber": "change_shares",
    "averageDailyVolumeQuantity": "avg_daily_volume",
    "daysToCoverQuantity": "days_to_cover",
    "revisionFlag": "revision_flag",
    "stockSplitFlag": "stock_split_flag",
}
_SI_NUMERIC = (
    "short_interest",
    "prev_short_interest",
    "change_pct",
    "change_shares",
    "avg_daily_volume",
    "days_to_cover",
)
#: FINRA 半月频 short interest 的发布延迟(结算日后 ~8 个工作日 16:00 ET 才公示)。
PUBLICATION_LAG_BD = 8


def parse_regsho(text: str) -> pd.DataFrame:
    """CNMS pipe 文本 -> 规范列名的 typed frame(short volume 有小数,保留 float)。

    真实文件以裸行数 trailer 结尾(单字段行)且历史文件为 \\r\\n 行尾 — 都在此吞掉。
    """
    df = pd.read_csv(io.StringIO(text), sep="|")
    df = df[df["Symbol"].notna()]  # trailer 行只有 Date 字段,Symbol 为 NaN
    df = df.rename(columns=_REGSHO_RENAME)[list(_REGSHO_RENAME.values())]
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    for c in ("short_volume", "short_exempt_volume", "total_volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["symbol"] = df["symbol"].astype(str)
    return df


def parse_short_interest_csv(text: str) -> pd.DataFrame:
    """consolidatedShortInterest 的 vendor-verbatim CSV -> frame(列名保持 vendor 原样)。"""
    return pd.read_csv(io.StringIO(text))


def normalize_short_interest(
    df: pd.DataFrame, *, publication_lag_bd: int = PUBLICATION_LAG_BD
) -> pd.DataFrame:
    """vendor 列名 -> 规范列,并派生 ``publication_date``(PIT 对齐的唯一合法日期)。

    FINRA 半月频 short interest 在 settlementDate 后约 8 个工作日(16:00 ET)才公示;
    用 settlementDate 对齐价格 = lookahead。消费方必须以 ``publication_date`` 之后的
    首个交易日为信号生效日(见 :func:`quant.data.shortdata.panels.pit_align`)。
    """
    out = df.rename(columns=_SI_RENAME)
    cols = [
        "symbol",
        "settlement_date",
        "publication_date",
        "short_interest",
        "prev_short_interest",
        "change_pct",
        "change_shares",
        "avg_daily_volume",
        "days_to_cover",
        "exchange_code",
        "market_class",
    ]
    # coerce + 剔除结算日不可解析的行:真实归档有个位数 vendor 畸形行(2018 DOD ETN
    # 引号错乱导致列滑移)—— 别让 4/3.86M 行毒死整个加载
    out["settlement_date"] = pd.to_datetime(
        out["settlement_date"], format="%Y-%m-%d", errors="coerce"
    )
    out = out[out["settlement_date"].notna()].copy()
    for c in _SI_NUMERIC:
        # float64 恒定(int 列混入 NaN 会漂移成 float — 干脆钉死,契约 schema 稳定)
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    out["symbol"] = out["symbol"].astype(str)
    out["publication_date"] = out["settlement_date"] + pd.offsets.BusinessDay(publication_lag_bd)
    return out[cols]


# --------------------------------------------------------------------- archive layout
# <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.txt          轨 B vendor-verbatim
# <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.unavailable  保留窗外(403)/长期缺失标记
# <root>/raw/finra/short_interest/consolidated_{Y-m-d}.csv 轨 A vendor-verbatim(分区=结算日)


def regsho_dir(root: Path | str) -> Path:
    return Path(root) / "raw" / "finra" / "regsho"


def short_interest_dir(root: Path | str) -> Path:
    return Path(root) / "raw" / "finra" / "short_interest"


def _business_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def plan_regsho_days(root: Path | str, start: date, end: date) -> list[date]:
    """待抓的工作日 = [start, end] 减去已归档、减去已标记不可得 — 幂等,cron 重跑零流量。"""
    d = regsho_dir(root)
    plan = []
    for day in _business_days(start, end):
        ymd = day.strftime("%Y%m%d")
        if (d / f"CNMSshvol{ymd}.txt").exists() or (d / f"CNMSshvol{ymd}.unavailable").exists():
            continue
        plan.append(day)
    return plan


def plan_short_interest(root: Path | str, partitions: list[str]) -> list[str]:
    """待抓的结算日分区 = vendor 可得分区 减去已归档 — 幂等。"""
    d = short_interest_dir(root)
    return [p for p in partitions if not (d / f"consolidated_{p}.csv").exists()]


# ------------------------------------------------------------------- network transport
# 结构化鸭子类型:tests 注入 FakeSession,生产用 requests.Session。


class _HttpResponse(Protocol):
    status_code: int
    text: str
    content: bytes


class HttpSession(Protocol):
    """归档器需要的最小 HTTP 面(requests.Session 天然满足)。"""

    def get(self, url: str, timeout: float = 30.0) -> _HttpResponse: ...


class PostSession(Protocol):
    """FINRA Query API 取数面(requests.Session 天然满足)。"""

    def post(self, url: str, json: dict[str, Any], timeout: float = 60.0) -> _HttpResponse: ...


FINRA_API = "https://api.finra.org"
_SI_DATASET = "/data/group/otcMarket/name/consolidatedShortInterest"
_SI_PARTITIONS = "/partitions/group/otcMarket/name/consolidatedShortInterest"
#: FINRA Query API 免鉴权时单页上限(实测:limit>5000 仍只回 5000 行)。
SI_PAGE_SIZE = 5000


#: 404 连续多少天后视为永久缺失(假日/该日无文件),写 .unavailable 标记停止重试。
MISSING_GRACE_DAYS = 7


def archive_regsho_day(
    root: Path | str,
    day: date,
    *,
    session: HttpSession,
    asof: date | None = None,
) -> str:
    """归档一天的 CNMS 文件(vendor-verbatim,原子写)。幂等:已归档/已标记即跳过。

    返回 ``archived`` / ``skip`` / ``unavailable``(403 保留窗外或长期 404)/
    ``missing``(近几日 404 = 可能还没发布,下次 cron 重试)/ ``error``。
    """
    d = regsho_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    ymd = day.strftime("%Y%m%d")
    out, marker = d / f"CNMSshvol{ymd}.txt", d / f"CNMSshvol{ymd}.unavailable"
    if out.exists() or marker.exists():
        return "skip"
    resp = session.get(regsho_url(day), timeout=30.0)
    if resp.status_code == 200:
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(out)
        return "archived"
    if resp.status_code == 403:
        marker.touch()  # 保留窗外,永不再试
        return "unavailable"
    if resp.status_code == 404:
        # 近几日的 404 = 文件可能还没发布(当日盘后才出),先不标记
        if ((asof or date.today()) - day).days <= MISSING_GRACE_DAYS:
            return "missing"
        marker.touch()  # 假日/永缺
        return "unavailable"
    return "error"


def list_short_interest_partitions(*, session: HttpSession) -> list[str]:
    """vendor 侧可得的结算日分区(ISO 日期,升序)— /partitions 端点。"""
    resp = session.get(FINRA_API + _SI_PARTITIONS, timeout=30.0)
    if resp.status_code != 200:
        raise RuntimeError(f"FINRA partitions endpoint HTTP {resp.status_code}")
    doc = json.loads(resp.text)
    return sorted(p["partitions"][0] for p in doc["availablePartitions"])


def archive_short_interest_partition(
    root: Path | str,
    settlement: str,
    *,
    session: PostSession,
    page_size: int = SI_PAGE_SIZE,
) -> str:
    """归档一个结算日分区:limit/offset 分页取 CSV,合并为单 header 文件(原子写)。

    幂等:已归档即跳过(``skip``)。204/空页 = 该分区无行(``empty``,不落文件)。
    """
    d = short_interest_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"consolidated_{settlement}.csv"
    if out.exists():
        return "skip"
    lines: list[str] = []
    offset = 0
    while True:
        body = {
            "limit": page_size,
            "offset": offset,
            "compareFilters": [
                {"compareType": "EQUAL", "fieldName": "settlementDate", "fieldValue": settlement}
            ],
        }
        resp = session.post(FINRA_API + _SI_DATASET, json=body, timeout=60.0)
        if resp.status_code == 204:
            rows: list[str] = []
        elif resp.status_code == 200:
            page = resp.text.strip().splitlines()
            if offset == 0 and page:
                lines.append(page[0])  # header 只保留一次
            rows = page[1:] if page else []
        else:
            raise RuntimeError(f"FINRA SI partition {settlement} HTTP {resp.status_code}")
        lines.extend(rows)
        if len(rows) < page_size:
            break
        offset += page_size
    if len(lines) <= 1:
        return "empty"
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.replace(out)
    return "archived"


# ------------------------------------------------------------ loaders (schema-on-read)


def _symbol_clause(symbols: list[str] | None, col: str) -> str:
    if not symbols:
        return ""
    quoted = ", ".join("'" + s.replace("'", "''") + "'" for s in symbols)
    return f"where {col} in ({quoted})"


def _and_symbol_clause(symbols: list[str] | None, col: str) -> str:
    clause = _symbol_clause(symbols, col)
    return clause.replace("where", "and", 1) if clause else ""


def load_short_volume(
    root: Path | str,
    *,
    symbols: list[str] | None = None,
) -> pd.DataFrame:
    """整个 Reg SHO 归档 -> 规范长表(duckdb 扫 pipe 文本,千个文件也秒级)。"""
    import duckdb

    glob = str(regsho_dir(root) / "CNMSshvol*.txt")
    q = f"""
        select
            strptime(cast("Date" as varchar), '%Y%m%d')  as date,
            "Symbol"                                     as symbol,
            cast("ShortVolume" as double)                as short_volume,
            cast("ShortExemptVolume" as double)          as short_exempt_volume,
            cast("TotalVolume" as double)                as total_volume,
            "Market"                                     as market
        from read_csv(
            '{glob}', delim='|', header=true, union_by_name=true,
            strict_mode=false, null_padding=true, all_varchar=true
        )
        where "Symbol" is not null {_and_symbol_clause(symbols, '"Symbol"')}
        order by date, symbol
    """
    return duckdb.sql(q).df()


def load_short_interest(
    root: Path | str,
    *,
    symbols: list[str] | None = None,
    publication_lag_bd: int = PUBLICATION_LAG_BD,
) -> pd.DataFrame:
    """整个半月频 short interest 归档 -> 规范表(含派生 publication_date)。"""
    import duckdb

    glob = str(short_interest_dir(root) / "consolidated_*.csv")
    # 显式 RFC 方言:vendor 数据同时混用引号加倍("")和字面反斜杠(A\/S),
    # duckdb 自动嗅探直接炸 —— 钉死 delim/quote/escape,反斜杠当内容保留。
    q = f"""
        select * from read_csv(
            '{glob}', header=true, all_varchar=true, union_by_name=true,
            delim=',', quote='"', escape='"', strict_mode=false
        )
        {_symbol_clause(symbols, '"symbolCode"')}
    """
    raw = duckdb.sql(q).df()
    out = normalize_short_interest(raw, publication_lag_bd=publication_lag_bd)
    return out.sort_values(["settlement_date", "symbol"]).reset_index(drop=True)


def export_warehouse_snapshots(root: Path | str, out_dir: Path | str) -> dict[str, Path]:
    """归档目录 -> 两个规范 parquet 快照(warehouse dbt staging 的 var 指向它们)。

    这就是 ADR-0003 的"封印快照"一步:raw 文本保持 vendor-verbatim,规范化 schema
    在此物化一次,dbt 只做声明式 SQL。返回 ``{"short_interest": ..., "short_volume": ...}``。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "short_interest": out / "short_interest.parquet",
        "short_volume": out / "short_volume.parquet",
    }
    load_short_interest(root).to_parquet(paths["short_interest"], index=False)
    load_short_volume(root).to_parquet(paths["short_volume"], index=False)
    return paths
