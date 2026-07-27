"""quant.data.warehouse_report — 动态数据仓库状态页生成器的 spec。

喂一个假的 config/data_contracts 目录 + 一份假的 fornax 库存 JSON,断言:契约表、可达性
(落盘 vs 仅声明)、库存 x 市场汇总、新鲜度分类(fresh/stale/unknown/declared-only/frozen)。
纯逻辑、零网络、零 fornax。同时覆盖两件事:离 fornax 的降级视图、以及旧 ``zones`` 库存形态的桥接。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from quant.data.contract import load_catalog
from quant.data.warehouse_report import (
    DECLARED_ONLY,
    ENDPOINT_ONLY,
    FRESH,
    FROZEN,
    STALE,
    UNKNOWN,
    Inventory,
    build_report,
    generate,
    market_of,
    render_markdown,
)

# ---------------------------------------------------------------- fixtures


def _write_contract(directory: Path, cid: str, **over: object) -> None:
    """Write one <id>.yaml under a fake contracts dir with sensible rolling defaults."""
    body: dict[str, object] = {
        "id": cid,
        "source": "eodhd",
        "stage": "bars",
        "path": f"{cid.split('.')[-1]}/US/{{code}}.parquet",
        "grain": "code x date",
        "schema": {"date": "datetime", "close": "float"},
        "coverage": {"start": "2004-01-01", "end": "rolling"},
        "cadence": "daily",
        "freshness_sla_days": 7,
        "owner": "test-team",
    }
    body.update(over)
    lines = [f"id: {body['id']}", f"source: {body['source']}", f"stage: {body['stage']}"]
    lines.append(f"path: {body['path']}")
    lines.append(f"grain: {body['grain']}")
    lines.append("schema:")
    for col, kind in body["schema"].items():  # type: ignore[union-attr]
        lines.append(f"  {col}: {kind}")
    cov = body["coverage"]
    lines.append("coverage:")
    lines.append(f"  start: '{cov['start']}'")  # type: ignore[index]
    lines.append(f"  end: {cov['end']}")  # type: ignore[index]
    lines.append(f"cadence: {body['cadence']}")
    sla = body["freshness_sla_days"]
    lines.append(f"freshness_sla_days: {'null' if sla is None else sla}")
    lines.append(f"owner: {body['owner']}")
    (directory / f"{cid.replace('.', '_')}.yaml").write_text("\n".join(lines), encoding="utf-8")


def _catalog(tmp_path: Path) -> Path:
    """A fake catalog: two markets, one frozen dataset, one that will have no inventory axis."""
    d = tmp_path / "contracts"
    d.mkdir()
    _write_contract(d, "us.eod")  # rolling, will be fresh
    _write_contract(d, "us.dividends")  # rolling, will be stale
    _write_contract(d, "cn.price")  # rolling, no axis -> declared-only
    _write_contract(
        d, "us.symbol_lists", coverage={"start": "2004-01-01", "end": "2020-01-01"}
    )  # frozen
    return d


def _inventory_dict() -> dict[str, object]:
    return {
        "as_of": "2026-07-18T03:00:00+00:00",
        "host": "fornax",
        "axes": {
            # id-exact match, recent -> fresh
            "us.eod": {
                "files": 5511,
                "mb": 1843.2,
                "min_date": "2004-01-05",
                "max_date": "2026-07-17",
                "last_fetched": "2026-07-18T03:00:00+00:00",
            },
            # id-exact match, stale (max_date far behind asof, SLA 7d)
            "us.dividends": {
                "files": 5000,
                "mb": 12.0,
                "min_date": "2004-01-05",
                "max_date": "2026-01-01",
            },
            # id-exact match but frozen coverage -> classified FROZEN not fresh/stale
            "us.symbol_lists": {"files": 12, "mb": 0.3, "max_date": "2020-01-01"},
        },
        "failures": [
            {"key": "eod/US/BADSYM", "error": "OSError: forbidden", "at": "2026-07-18T02:10:00Z"}
        ],
    }


# ---------------------------------------------------------------- market inference


def test_market_of_maps_id_prefix() -> None:
    assert market_of("us.eod") == "US"
    assert market_of("cn.price") == "CN (A股)"
    assert market_of("xa.commodities") == "XA (跨资产)"
    assert market_of("weird.thing") == "weird"  # unknown prefix falls back to the raw token


# ---------------------------------------------------------------- reachability + freshness


def test_reachability_and_freshness_classification(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    inv = Inventory.from_dict(_inventory_dict())
    report = build_report(catalog, inv, asof=date(2026, 7, 18))

    by_id = {c["id"]: c for c in report["contracts"]}

    # us.eod: materialized + fresh (max_date 2026-07-17, asof 2026-07-18, lag 1 <= 7)
    assert by_id["us.eod"]["reachable"] is True
    assert by_id["us.eod"]["freshness"] == FRESH
    assert by_id["us.eod"]["lag_days"] == 1
    assert by_id["us.eod"]["files"] == 5511

    # us.dividends: materialized but stale (max_date 2026-01-01 -> lag far > 7)
    assert by_id["us.dividends"]["reachable"] is True
    assert by_id["us.dividends"]["freshness"] == STALE

    # cn.price: no inventory axis -> declared-only, not reachable
    assert by_id["cn.price"]["reachable"] is False
    assert by_id["cn.price"]["freshness"] == DECLARED_ONLY
    assert by_id["cn.price"]["files"] is None

    # us.symbol_lists: materialized but frozen coverage -> FROZEN
    assert by_id["us.symbol_lists"]["reachable"] is True
    assert by_id["us.symbol_lists"]["freshness"] == FROZEN

    s = report["summary"]
    assert s["n_contracts"] == 4
    assert s["n_reachable"] == 3
    assert s["n_declared_only"] == 1
    assert s["n_fresh"] == 1
    assert s["n_stale"] == 1
    assert s["n_failures"] == 1

    # monitoring surfaces the stale row + the failure
    assert [r["id"] for r in report["monitoring"]["stale"]] == ["us.dividends"]
    assert report["monitoring"]["failures"][0]["key"] == "eod/US/BADSYM"


def test_inventory_market_rollup(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    report = build_report(catalog, Inventory.from_dict(_inventory_dict()), asof=date(2026, 7, 18))
    markets = {m["market"]: m for m in report["markets"]}

    # US rolls up the 3 materialized axes; CN has a declared-only contract, 0 materialized
    assert markets["US"]["n_contracts"] == 3
    assert markets["US"]["n_reachable"] == 3
    assert markets["US"]["files"] == 5511 + 5000 + 12
    assert markets["CN (A股)"]["n_reachable"] == 0
    assert markets["CN (A股)"]["files"] == 0


# ---------------------------------------------------------------- off-host degradation


def test_unavailable_inventory_degrades_to_declared_only(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    report = build_report(catalog, Inventory.unavailable(), asof=date(2026, 7, 18))

    assert report["inventory_available"] is False
    assert report["summary"]["n_reachable"] == 0
    assert all(c["freshness"] == DECLARED_ONLY for c in report["contracts"])
    # the page renders and says so, never crashes
    md = render_markdown(report)
    assert "unavailable off-host" in md
    assert "# 数据仓库状态" in md


def test_missing_inventory_file_is_unavailable(tmp_path: Path) -> None:
    inv = Inventory.from_path(tmp_path / "does_not_exist.json")
    assert inv.available is False
    assert Inventory.from_path(None).available is False


# ---------------------------------------------------------------- legacy zones bridging


def test_legacy_zones_shape_bridges_by_path_token(tmp_path: Path) -> None:
    """scripts/eodhd_archive.py --inventory emits {zones:{name:{files,mb}}} keyed by dir name.

    A zone key ``eod`` must bridge to contract ``us.eod`` (path ``eod/US/{code}.parquet``)
    even though the key is not the contract id. No dates -> UNKNOWN freshness (materialized
    but staleness can't be judged)."""
    catalog = load_catalog(_catalog(tmp_path))
    legacy = {
        "as_of": "2026-07-18T03:00:00+00:00",
        "zones": {"eod": {"files": 5511, "mb": 1843.2}},
        "done_keys": {"eod": 5511},
        "credits_spent_today": 12000,
    }
    inv = Inventory.from_dict(legacy)
    report = build_report(catalog, inv, asof=date(2026, 7, 18))
    by_id = {c["id"]: c for c in report["contracts"]}

    assert by_id["us.eod"]["reachable"] is True
    assert by_id["us.eod"]["match_key"] == "eod"
    assert by_id["us.eod"]["freshness"] == UNKNOWN  # files present, but no max_date/last_fetched
    assert "us.eod" in report["monitoring"]["unknown"]


# -------------------------------------------------- axis != archive endpoint (qs-2fgw)
#
# 一条**数据轴**的新鲜度 ≠ 某个**归档端点**最后一次被拉的时间。最危险的情形正是两者背离而
# 页面一切正常:vendor 停更 / schema 变了,轴上最新观测停在三个月前,而 cron 每天照拉不误。
# 下面三个测试把这个区分钉死:时间上(抓取时间不能冒充观测日期)、身份上(一个被多个契约
# 共用的归档 key 是端点,不是轴)。


def _sla_catalog(tmp_path: Path) -> Path:
    """Two FINRA-shaped contracts under one shared archive dir + one id-matched axis."""
    d = tmp_path / "contracts_sla"
    d.mkdir()
    _write_contract(d, "us.short_volume", path="raw/finra/regsho/CNMSshvol{yyyymmdd}.txt")
    _write_contract(
        d, "us.short_interest", path="raw/finra/short_interest/consolidated_{settle}.csv"
    )
    return d


def test_endpoint_fetched_yesterday_cannot_hide_a_three_month_stale_axis(tmp_path: Path) -> None:
    # THE scenario: the cron pulled the archive endpoint yesterday (last_fetched 2026-07-17)
    # but the newest observation on the axis is 2026-04-18 — three months back, SLA 7d.
    # Verdict must be STALE (measured on the axis), never OK (measured on the fetch).
    catalog = load_catalog(_catalog(tmp_path))
    inv = Inventory.from_dict(
        {
            "as_of": "2026-07-18T03:00:00+00:00",
            "axes": {
                "us.eod": {
                    "files": 5511,
                    "mb": 10.0,
                    "min_date": "2004-01-05",
                    "max_date": "2026-04-18",  # the AXIS stopped three months ago
                    "last_fetched": "2026-07-17T03:00:00+00:00",  # the ENDPOINT ran yesterday
                }
            },
        }
    )
    by_id = {c["id"]: c for c in build_report(catalog, inv, asof=date(2026, 7, 18))["contracts"]}
    assert by_id["us.eod"]["freshness"] == STALE
    assert by_id["us.eod"]["lag_days"] == 91  # 2026-04-18 -> 2026-07-18, NOT 1 day
    assert by_id["us.eod"]["last_fetched"] == "2026-07-17T03:00:00+00:00"  # endpoint still shown


def test_a_recent_fetch_with_no_axis_observation_date_is_not_fresh(tmp_path: Path) -> None:
    # The silent-failure shape actually on the committed page today (us.edgar_fundamentals:
    # "🟢 fresh, lag 5, max_date —"): the axis carries NO observation date at all, so the
    # freshness verdict was being read off `last_fetched`. A fetch timestamp is evidence that
    # the cron ran, never evidence that the DATA is current — with a 240d SLA such an axis
    # would look green forever while the vendor sat dead.
    catalog = load_catalog(_catalog(tmp_path))
    inv = Inventory.from_dict(
        {
            "as_of": "2026-07-18T03:00:00+00:00",
            "axes": {"us.eod": {"files": 65, "mb": 5576.2, "last_fetched": "2026-07-17T03:00:00Z"}},
        }
    )
    report = build_report(catalog, inv, asof=date(2026, 7, 18))
    by_id = {c["id"]: c for c in report["contracts"]}
    assert by_id["us.eod"]["reachable"] is True  # the files ARE on disk
    assert by_id["us.eod"]["freshness"] == ENDPOINT_ONLY
    assert by_id["us.eod"]["freshness"] != FRESH
    assert by_id["us.eod"]["lag_days"] is None  # no lag can be computed against the SLA
    assert "us.eod" in report["monitoring"]["endpoint_only"]
    assert report["summary"]["n_endpoint_only"] == 1


def test_one_archive_key_claimed_by_two_contracts_is_an_endpoint_not_an_axis(
    tmp_path: Path,
) -> None:
    # scripts/finra_archive.py writes BOTH the daily Reg SHO short-volume files and the
    # half-monthly short-interest partitions under raw/finra/. An inventory that scans the
    # directory emits ONE key `finra` — whose dates belong to whichever axis is still moving.
    # Attributing them to both would let the daily flow archive vouch for a dead half-monthly
    # stock axis, which is precisely the failure this ticket names.
    catalog = load_catalog(_sla_catalog(tmp_path))
    inv = Inventory.from_dict(
        {
            "as_of": "2026-07-18T03:00:00+00:00",
            "axes": {
                "finra": {"files": 2100, "mb": 900.0, "max_date": "2026-07-17"},
            },
        }
    )
    report = build_report(catalog, inv, asof=date(2026, 7, 18))
    by_id = {c["id"]: c for c in report["contracts"]}
    for cid in ("us.short_volume", "us.short_interest"):
        assert by_id[cid]["reachable"] is True  # something is on disk...
        assert by_id[cid]["freshness"] == ENDPOINT_ONLY  # ...but not per-axis evidence
        assert by_id[cid]["match_key"] == "finra"
    assert report["summary"]["n_fresh"] == 0


def test_short_and_edgar_axes_carry_their_declared_sla_off_host() -> None:
    # AC: the report shows freshness vs the CONTRACT SLA for the FINRA short + EDGAR axes,
    # and says so when the verdict is declared-only. Numbers come from the committed
    # config/data_contracts/*.yaml, not from this test.
    report, markdown = generate(inventory_path=None)
    by_id = {c["id"]: c for c in report["contracts"]}
    for cid, sla in (
        ("us.short_volume", 5),
        ("us.short_interest", 30),
        ("us.edgar_fundamentals", 240),
    ):
        assert by_id[cid]["freshness_sla_days"] == sla
        assert by_id[cid]["freshness"] == DECLARED_ONLY  # no fornax scan off-host
    # the SLA is on the PAGE next to the verdict, not only in the JSON
    assert "SLA(d)" in markdown
    assert "declared-only" in markdown


def test_monitoring_table_separates_axis_max_date_from_endpoint_fetch(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    report = build_report(catalog, Inventory.from_dict(_inventory_dict()), asof=date(2026, 7, 18))
    md = render_markdown(report)
    header = next(line for line in md.split("\n") if line.startswith("| id | freshness"))
    for col in ("SLA(d)", "max_date(轴)", "last_fetched(端点)"):
        assert col in header, f"{col} missing from the monitoring table header: {header}"


# ---------------------------------------------------------------- end-to-end generate


def test_generate_returns_report_and_markdown(tmp_path: Path) -> None:
    inv_path = tmp_path / "inv.json"
    inv_path.write_text(json.dumps(_inventory_dict()), encoding="utf-8")
    report, markdown = generate(
        contracts_dir=_catalog(tmp_path), inventory_path=inv_path, asof=date(2026, 7, 18)
    )
    assert report["inventory_available"] is True
    assert isinstance(markdown, str)
    for section in ("数据契约", "数据可达性", "归档库存 x 市场", "数据监控"):
        assert section in markdown
    # the fresh/stale badges render
    assert "🟢 fresh" in markdown
    assert "🔴 stale" in markdown


def test_real_catalog_declared_only_view_is_stable() -> None:
    """The committed config/data_contracts/ renders off-host without a fornax scan."""
    report, markdown = generate(inventory_path=None)
    assert report["inventory_available"] is False
    assert report["summary"]["n_contracts"] >= 30
    assert markdown.startswith("# 数据仓库状态")


# ---------------------------------------------------------------- cross-validation (qs-m74.6)
def _xval_dict() -> list[dict[str, object]]:
    return [
        {
            "domain": "us_eod",
            "canonical": "eodhd",
            "corroborators": ["yahoo"],
            "n_pairs": 2,
            "n_flagged": 1,
            "flagged_symbols": ["MO"],
            "canonical_suspects": [],
            "pairs": [
                {
                    "symbol": "MO",
                    "corroborator": "yahoo",
                    "verdict": "fail",
                    "correlation": 0.9925,
                    "max_abs_diff": 0.039,
                    "n_divergent": 13,
                    "divergent_dates": ["2005-03-11"],
                }
            ],
        }
    ]


def test_render_shows_cross_validation_section(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    report = build_report(catalog, Inventory.unavailable(), asof=date(2026, 7, 18))
    report["cross_validation"] = _xval_dict()
    md = render_markdown(report)
    assert "## 5. 交叉验证" in md
    assert "us_eod" in md and "MO" in md and "eodhd" in md


def test_build_report_threads_cross_validation(tmp_path: Path) -> None:
    catalog = load_catalog(_catalog(tmp_path))
    report = build_report(
        catalog, Inventory.unavailable(), asof=date(2026, 7, 18), cross_validation=_xval_dict()
    )
    assert report["cross_validation"] == _xval_dict()


def test_generate_loads_cross_validation_json(tmp_path: Path) -> None:
    xval_path = tmp_path / "xval.json"
    xval_path.write_text(json.dumps(_xval_dict()), encoding="utf-8")
    report, md = generate(contracts_dir=_catalog(tmp_path), cross_validation_path=xval_path)
    assert report["cross_validation"] == _xval_dict()
    assert "## 5. 交叉验证" in md
