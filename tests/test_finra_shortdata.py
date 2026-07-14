"""FINRA 空头双轨数据线(quant.data.shortdata)的合成数据测试 — 零网络。

轨 A:半月频 consolidated equity short interest(存量,~T+8 发布 → PIT 关键)。
轨 B:日度 Reg SHO short volume(流量,CNMS pipe 分隔文本)。
测试名即 spec:发布日前可见即违规、幂等归档绝不重复抓、vendor 字段名到规范列的映射。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from quant.data.shortdata import finra, panels

# ---------------------------------------------------------------- track B: Reg SHO daily

# 真实文件以裸行数 trailer 结尾(如 "3"),且历史文件是 \r\n 行尾 — 解析必须都吞得下
REGSHO_TEXT = (
    "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\r\n"
    "20260710|AAPL|737987.005699|629|981401.791053|B,Q,N\r\n"
    "20260710|MSFT|1443310.212324|1554|2193001.237343|B,Q,N\r\n"
    "20260710|ZZZZ|857|0|2510.478800|Q\r\n"
    "3\r\n"
)


def test_regsho_url_embeds_yyyymmdd() -> None:
    assert (
        finra.regsho_url(date(2026, 7, 10))
        == "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20260710.txt"
    )


def test_parse_regsho_pipe_text_to_typed_frame() -> None:
    df = finra.parse_regsho(REGSHO_TEXT)
    assert list(df.columns) == [
        "date",
        "symbol",
        "short_volume",
        "short_exempt_volume",
        "total_volume",
        "market",
    ]
    assert len(df) == 3
    assert df["date"].dtype.kind == "M"  # yyyymmdd int -> datetime
    assert df["date"].iloc[0] == pd.Timestamp("2026-07-10")
    assert df["symbol"].tolist() == ["AAPL", "MSFT", "ZZZZ"]
    # FINRA short volume carries fractional shares — keep float, don't truncate
    assert df["short_volume"].iloc[0] == 737987.005699
    assert df["total_volume"].iloc[2] == 2510.478800


# ------------------------------------------------- track A: consolidated short interest

SI_CSV = (
    '"accountingYearMonthNumber","symbolCode","issueName","issuerServicesGroupExchangeCode",'
    '"marketClassCode","currentShortPositionQuantity","previousShortPositionQuantity",'
    '"stockSplitFlag","averageDailyVolumeQuantity","daysToCoverQuantity","revisionFlag",'
    '"changePercent","changePreviousNumber","settlementDate"\n'
    '"20200415","AAPL","Apple Inc. Common Stock","R","NNM","34636195","39059449",,'
    '"38275532","1.00",,"-11.32","-4423254","2020-04-15"\n'
    '"20200415","AAALF","Aareal Bank AG AKT","S","OTC","79128","100172",,'
    '"0","999.99",,"-21.01","-21044","2020-04-15"\n'
)


def test_parse_short_interest_csv_keeps_vendor_columns() -> None:
    df = finra.parse_short_interest_csv(SI_CSV)
    assert len(df) == 2
    assert "symbolCode" in df.columns and "settlementDate" in df.columns
    assert df["currentShortPositionQuantity"].tolist() == [34636195, 79128]


def test_normalize_short_interest_maps_vendor_names_to_canonical() -> None:
    out = finra.normalize_short_interest(finra.parse_short_interest_csv(SI_CSV))
    row = out[out["symbol"] == "AAPL"].iloc[0]
    assert row["settlement_date"] == pd.Timestamp("2020-04-15")
    assert row["short_interest"] == 34636195
    assert row["prev_short_interest"] == 39059449
    assert row["change_pct"] == -11.32
    assert row["avg_daily_volume"] == 38275532
    assert row["days_to_cover"] == 1.00
    assert row["market_class"] == "NNM"


def test_normalize_short_interest_publication_date_is_settlement_plus_8_business_days() -> None:
    """FINRA ~T+8 个工作日才发布 — 用 settlementDate 对齐价格 = lookahead。

    2020-04-15(周三)+ 8 个工作日 = 2020-04-27(周一)。
    """
    out = finra.normalize_short_interest(finra.parse_short_interest_csv(SI_CSV))
    assert (out["publication_date"] == pd.Timestamp("2020-04-27")).all()
    assert (out["publication_date"] > out["settlement_date"]).all()


def test_normalize_short_interest_drops_rows_with_unparseable_settlement_date() -> None:
    """真实归档里有个位数的 vendor 畸形行(2018 年 DOD ETN 引号错乱,结算日列滑成数字)
    —— 规范化时剔除,不让 4/3,859,346 行毒死整个加载。"""
    broken = (
        SI_CSV + '"20180329","DOD","ELEMENTS mangled","E","ARCA","613",,,,,,"-73.55","-142423"\n'
    )
    out = finra.normalize_short_interest(finra.parse_short_interest_csv(broken))
    assert "DOD" not in set(out["symbol"])
    assert len(out) == 2


def test_normalize_short_interest_custom_lag() -> None:
    out = finra.normalize_short_interest(
        finra.parse_short_interest_csv(SI_CSV), publication_lag_bd=10
    )
    assert (out["publication_date"] == pd.Timestamp("2020-04-29")).all()


# ------------------------------------------------------------- idempotent archive plans


def test_plan_regsho_skips_archived_and_unavailable_days(tmp_path: Path) -> None:
    """幂等:已归档 / 已标记不可得(保留窗外 403)的日子绝不重复抓;周末从不在计划里。"""
    d = finra.regsho_dir(tmp_path)
    d.mkdir(parents=True)
    (d / "CNMSshvol20260706.txt").write_text("archived")
    (d / "CNMSshvol20260707.unavailable").touch()
    plan = finra.plan_regsho_days(tmp_path, date(2026, 7, 3), date(2026, 7, 10))
    # 7/4-7/5 weekend; 7/6 archived; 7/7 marked unavailable
    assert plan == [date(2026, 7, 3), date(2026, 7, 8), date(2026, 7, 9), date(2026, 7, 10)]


def test_plan_short_interest_skips_archived_partitions(tmp_path: Path) -> None:
    d = finra.short_interest_dir(tmp_path)
    d.mkdir(parents=True)
    (d / "consolidated_2026-06-15.csv").write_text("archived")
    plan = finra.plan_short_interest(tmp_path, ["2026-05-29", "2026-06-15", "2026-06-30"])
    assert plan == ["2026-05-29", "2026-06-30"]


# --------------------------------------------------------- archive with injected transport


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text
        self.content = text.encode()


class _FakeSession:
    """记录调用的假 transport — 测试零网络。get(url) 按预置表回应。"""

    def __init__(self, responses: dict[str, _FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url: str, timeout: float = 30.0) -> _FakeResponse:
        self.calls.append(url)
        return self.responses.get(url, _FakeResponse(404))


def test_archive_regsho_writes_file_and_unavailable_marker(tmp_path: Path) -> None:
    ok_day, gone_day = date(2026, 7, 10), date(2018, 1, 2)
    session = _FakeSession(
        {
            finra.regsho_url(ok_day): _FakeResponse(200, REGSHO_TEXT),
            finra.regsho_url(gone_day): _FakeResponse(403),
        }
    )
    assert finra.archive_regsho_day(tmp_path, ok_day, session=session) == "archived"
    assert finra.archive_regsho_day(tmp_path, gone_day, session=session) == "unavailable"
    d = finra.regsho_dir(tmp_path)
    # vendor-verbatim(逐字节,\r\n 不动)
    assert (d / "CNMSshvol20260710.txt").read_bytes() == REGSHO_TEXT.encode()
    assert (d / "CNMSshvol20180102.unavailable").exists()
    # 幂等:重跑零网络调用
    n_calls = len(session.calls)
    assert finra.archive_regsho_day(tmp_path, ok_day, session=session) == "skip"
    assert finra.archive_regsho_day(tmp_path, gone_day, session=session) == "skip"
    assert len(session.calls) == n_calls


def test_archive_regsho_404_today_is_not_marked_permanent(tmp_path: Path) -> None:
    """当日 404 = 文件还没发布,不能永久标记(明天 cron 还要再试)。"""
    today = date(2026, 7, 13)
    session = _FakeSession({})
    assert finra.archive_regsho_day(tmp_path, today, session=session, asof=today) == "missing"
    assert not (finra.regsho_dir(tmp_path) / "CNMSshvol20260713.unavailable").exists()
    # 一周后仍 404(假日/永缺)→ 标记,不再重试
    later = date(2026, 7, 22)
    assert finra.archive_regsho_day(tmp_path, today, session=session, asof=later) == "unavailable"
    assert (finra.regsho_dir(tmp_path) / "CNMSshvol20260713.unavailable").exists()


def test_archive_short_interest_partition_merges_pages_verbatim(tmp_path: Path) -> None:
    """分页取数(limit/offset)合并为单 header 的 vendor-verbatim CSV;幂等跳过。"""
    header, row1, row2, row3 = SI_CSV.strip().splitlines()[0], "r1", "r2", "r3"

    class _PagedSession:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, url: str, json: dict, timeout: float = 60.0) -> _FakeResponse:
            self.calls += 1
            offset = json["offset"]
            page = {0: [row1, row2], 2: [row3]}[offset]
            return _FakeResponse(200, "\n".join([header, *page]))

    session = _PagedSession()
    status = finra.archive_short_interest_partition(
        tmp_path, "2026-06-30", session=session, page_size=2
    )
    assert status == "archived"
    out = finra.short_interest_dir(tmp_path) / "consolidated_2026-06-30.csv"
    assert out.read_text() == "\n".join([header, row1, row2, row3]) + "\n"
    assert session.calls == 2
    # 幂等
    assert finra.archive_short_interest_partition(tmp_path, "2026-06-30", session=session) == "skip"
    assert session.calls == 2


# --------------------------------------------------------------- loaders (schema-on-read)

REGSHO_TEXT_D2 = """Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market
20260713|AAPL|500|0|1000|B,Q,N
20260713|TSLA|900|0|1000|Q
"""

SI_CSV_D2 = SI_CSV.replace("2020-04-15", "2020-04-30").replace("20200415", "20200430")


def _seed_archive(root: Path) -> None:
    rd = finra.regsho_dir(root)
    rd.mkdir(parents=True)
    (rd / "CNMSshvol20260710.txt").write_text(REGSHO_TEXT)
    (rd / "CNMSshvol20260713.txt").write_text(REGSHO_TEXT_D2)
    sd = finra.short_interest_dir(root)
    sd.mkdir(parents=True)
    (sd / "consolidated_2020-04-15.csv").write_text(SI_CSV)
    (sd / "consolidated_2020-04-30.csv").write_text(SI_CSV_D2)


def test_load_short_volume_reads_whole_archive_sorted(tmp_path: Path) -> None:
    _seed_archive(tmp_path)
    df = finra.load_short_volume(tmp_path)
    assert len(df) == 5
    assert df["date"].is_monotonic_increasing
    assert list(df.columns) == [
        "date",
        "symbol",
        "short_volume",
        "short_exempt_volume",
        "total_volume",
        "market",
    ]


def test_load_short_volume_symbol_filter(tmp_path: Path) -> None:
    _seed_archive(tmp_path)
    df = finra.load_short_volume(tmp_path, symbols=["AAPL"])
    assert df["symbol"].unique().tolist() == ["AAPL"]
    assert len(df) == 2


def test_load_short_interest_is_normalized_with_publication_date(tmp_path: Path) -> None:
    _seed_archive(tmp_path)
    df = finra.load_short_interest(tmp_path, symbols=["AAPL"])
    assert len(df) == 2
    assert set(df["settlement_date"]) == {
        pd.Timestamp("2020-04-15"),
        pd.Timestamp("2020-04-30"),
    }
    assert "publication_date" in df.columns
    assert (df["publication_date"] > df["settlement_date"]).all()


# ------------------------------------------------------------------- PIT panel alignment


def test_pit_align_value_never_visible_before_publication_date() -> None:
    """值在发布日前可见即违规 — settlement 2020-04-15 的 SI 只能从 2020-04-27(发布日)起出现。"""
    events = pd.DataFrame(
        {
            "symbol": ["AAPL", "AAPL"],
            "publication_date": [pd.Timestamp("2020-04-27"), pd.Timestamp("2020-05-12")],
            "value": [1.0, 2.0],
        }
    )
    idx = pd.bdate_range("2020-04-01", "2020-05-29")
    panel = panels.pit_align(events, idx, value_col="value")
    s = panel["AAPL"]
    assert s.loc[:"2020-04-24"].isna().all()  # 发布前:一律不可见
    assert s.loc["2020-04-27"] == 1.0  # 发布日(16:00 ET 公示,EOD 可见)
    assert s.loc["2020-05-11"] == 1.0  # ffill 到下一次发布前
    assert s.loc["2020-05-12":].eq(2.0).all()  # 新发布覆盖


def test_pit_align_weekend_publication_snaps_to_next_index_date() -> None:
    events = pd.DataFrame(
        {
            "symbol": ["X"],
            "publication_date": [pd.Timestamp("2020-04-25")],  # Saturday
            "value": [7.0],
        }
    )
    idx = pd.bdate_range("2020-04-20", "2020-05-01")
    panel = panels.pit_align(events, idx, value_col="value")
    assert panel["X"].loc[:"2020-04-24"].isna().all()
    assert panel["X"].loc["2020-04-27"] == 7.0  # next business day


def test_short_volume_ratio_panel_pivots_and_bounds() -> None:
    sv = finra.parse_regsho(REGSHO_TEXT)
    panel = panels.short_volume_ratio_panel(sv)
    assert set(panel.columns) == {"AAPL", "MSFT", "ZZZZ"}
    assert panel.index[0] == pd.Timestamp("2026-07-10")
    assert 0.0 <= panel.iloc[0]["AAPL"] <= 1.0
    assert abs(panel.iloc[0]["AAPL"] - 737987.005699 / 981401.791053) < 1e-12


# ------------------------------------------- warehouse snapshot export + data contracts


def test_export_warehouse_snapshots_writes_normalized_parquet(tmp_path: Path) -> None:
    """封印快照:归档目录 -> 两个规范 parquet(dbt staging 的 var 指向它们)。"""
    _seed_archive(tmp_path)
    out = finra.export_warehouse_snapshots(tmp_path, tmp_path / "snap")
    si = pd.read_parquet(out["short_interest"])
    sv = pd.read_parquet(out["short_volume"])
    assert {"symbol", "settlement_date", "publication_date", "short_interest"} <= set(si.columns)
    assert {"date", "symbol", "short_volume", "total_volume"} <= set(sv.columns)
    assert len(si) == 4 and len(sv) == 5


def test_short_interest_contract_validates_loader_output(tmp_path: Path) -> None:
    from quant.data.contract import load_contract, validate_contract
    from quant.data.quality import Severity

    _seed_archive(tmp_path)
    contract = load_contract("config/data_contracts/us_short_interest.yaml")
    assert contract.id == "us.short_interest"
    assert contract.pit is True  # 经 publication_date 消费才 PIT;notes 写明误用方式
    assert "settlement" in contract.grain
    df = finra.load_short_interest(tmp_path)
    verdict = validate_contract(contract, df, check_coverage_start=False)
    schema_checks = [c for c in verdict.checks if c.name == "schema"]
    assert schema_checks and schema_checks[0].severity is Severity.OK


def test_short_volume_contract_validates_loader_output(tmp_path: Path) -> None:
    from quant.data.contract import load_contract, validate_contract
    from quant.data.quality import Severity

    _seed_archive(tmp_path)
    contract = load_contract("config/data_contracts/us_short_volume.yaml")
    assert contract.id == "us.short_volume"
    assert "flow" in contract.notes.lower() or "流量" in contract.notes
    df = finra.load_short_volume(tmp_path)
    verdict = validate_contract(contract, df, check_coverage_start=False)
    schema_checks = [c for c in verdict.checks if c.name == "schema"]
    assert schema_checks and schema_checks[0].severity is Severity.OK


def test_contracts_register_in_catalog_without_id_collision() -> None:
    from quant.data.contract import load_catalog

    catalog = load_catalog()
    assert "us.short_interest" in catalog and "us.short_volume" in catalog
