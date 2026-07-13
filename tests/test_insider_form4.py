"""SEC Form 4 insider-transactions line — parser / store / PIT spec.

Synthetic data only, zero network. The quarterly SEC "Insider Transactions Data
Sets" zip carries TSV tables (SUBMISSION / NONDERIV_TRANS / REPORTINGOWNER);
`parse_form345_zip` normalizes them into one long frame. The PIT anchor is
FILING_DATE (EDGAR acceptance date — the datasets carry no intraday acceptance
time), never TRANS_DATE: aligning prices on the transaction date is lookahead
(filings arrive 0-2 days later).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd

from quant.data.insider.base import RECORD_COLS
from quant.data.insider.source import parse_form345_zip

# ---- synthetic quarterly zip ------------------------------------------------


def _tsv(rows: list[dict[str, str]], columns: list[str]) -> str:
    lines = ["\t".join(columns)]
    for r in rows:
        lines.append("\t".join(r.get(c, "") for c in columns))
    return "\n".join(lines) + "\n"


_SUB_COLS = [
    "ACCESSION_NUMBER",
    "FILING_DATE",
    "PERIOD_OF_REPORT",
    "DATE_OF_ORIG_SUB",
    "DOCUMENT_TYPE",
    "ISSUERCIK",
    "ISSUERNAME",
    "ISSUERTRADINGSYMBOL",
]
_TRANS_COLS = [
    "ACCESSION_NUMBER",
    "NONDERIV_TRANS_SK",
    "TRANS_DATE",
    "TRANS_FORM_TYPE",
    "TRANS_CODE",
    "TRANS_SHARES",
    "TRANS_PRICEPERSHARE",
    "TRANS_ACQUIRED_DISP_CD",
]
_OWNER_COLS = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP"]


def _make_zip(
    submissions: list[dict[str, str]],
    transactions: list[dict[str, str]],
    owners: list[dict[str, str]],
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SUBMISSION.tsv", _tsv(submissions, _SUB_COLS))
        zf.writestr("NONDERIV_TRANS.tsv", _tsv(transactions, _TRANS_COLS))
        zf.writestr("REPORTINGOWNER.tsv", _tsv(owners, _OWNER_COLS))
    return buf.getvalue()


def _sub(acc: str, filed: str, doc: str, ticker: str, cik: str = "0000001111") -> dict[str, str]:
    return {
        "ACCESSION_NUMBER": acc,
        "FILING_DATE": filed,
        "PERIOD_OF_REPORT": filed,
        "DOCUMENT_TYPE": doc,
        "ISSUERCIK": cik,
        "ISSUERNAME": "Test Corp",
        "ISSUERTRADINGSYMBOL": ticker,
    }


def _trans(
    acc: str, date: str, code: str, shares: str, price: str, ad: str, sk: str = "1"
) -> dict[str, str]:
    return {
        "ACCESSION_NUMBER": acc,
        "NONDERIV_TRANS_SK": sk,
        "TRANS_DATE": date,
        "TRANS_FORM_TYPE": "4",
        "TRANS_CODE": code,
        "TRANS_SHARES": shares,
        "TRANS_PRICEPERSHARE": price,
        "TRANS_ACQUIRED_DISP_CD": ad,
    }


def _owner(acc: str, cik: str, name: str) -> dict[str, str]:
    return {
        "ACCESSION_NUMBER": acc,
        "RPTOWNERCIK": cik,
        "RPTOWNERNAME": name,
        "RPTOWNER_RELATIONSHIP": "Officer",
    }


# ---- parser ------------------------------------------------------------------


def test_parse_normalizes_one_purchase_row() -> None:
    data = _make_zip(
        [_sub("acc-1", "05-FEB-2020", "4", "AAPL")],
        [_trans("acc-1", "03-FEB-2020", "P", "100.0", "310.5", "A")],
        [_owner("acc-1", "0000009999", "DOE JANE")],
    )
    out = parse_form345_zip(data)
    assert list(out.columns) == RECORD_COLS
    assert len(out) == 1
    row = out.iloc[0]
    assert row["accession"] == "acc-1"
    assert row["ticker"] == "AAPL"
    assert row["insider_cik"] == "0000009999"
    assert row["form_type"] == "4"
    assert row["code"] == "P"
    assert row["shares"] == 100.0
    assert row["price"] == 310.5
    assert row["acquired_disposed"] == "A"
    # dates are tz-aware UTC; the filing (acceptance) date is 2 days AFTER the trade
    assert row["filing_date"] == pd.Timestamp("2020-02-05", tz="UTC")
    assert row["transaction_date"] == pd.Timestamp("2020-02-03", tz="UTC")


def test_parse_keeps_only_form_4_and_4a() -> None:
    data = _make_zip(
        [
            _sub("acc-1", "05-FEB-2020", "4", "AAPL"),
            _sub("acc-2", "05-FEB-2020", "3", "AAPL"),
            _sub("acc-3", "05-FEB-2020", "5", "AAPL"),
            _sub("acc-4", "06-FEB-2020", "4/A", "AAPL"),
        ],
        [
            _trans("acc-1", "03-FEB-2020", "P", "100", "310", "A"),
            _trans("acc-2", "03-FEB-2020", "P", "100", "310", "A"),
            _trans("acc-3", "03-FEB-2020", "P", "100", "310", "A"),
            _trans("acc-4", "03-FEB-2020", "P", "120", "310", "A"),
        ],
        [_owner(f"acc-{i}", "0000009999", "DOE JANE") for i in (1, 2, 3, 4)],
    )
    out = parse_form345_zip(data)
    assert sorted(out["form_type"].unique()) == ["4", "4/A"]
    assert sorted(out["accession"]) == ["acc-1", "acc-4"]


def test_parse_filters_tickers_and_drops_dateless_rows() -> None:
    data = _make_zip(
        [
            _sub("acc-1", "05-FEB-2020", "4", "AAPL"),
            _sub("acc-2", "05-FEB-2020", "4", "ZZZC"),
            _sub("acc-3", "05-FEB-2020", "4", "AAPL"),
        ],
        [
            _trans("acc-1", "03-FEB-2020", "P", "100", "310", "A"),
            _trans("acc-2", "03-FEB-2020", "P", "100", "310", "A"),
            _trans("acc-3", "", "P", "100", "310", "A"),  # no TRANS_DATE -> dropped
        ],
        [_owner(f"acc-{i}", "0000009999", "DOE JANE") for i in (1, 2, 3)],
    )
    out = parse_form345_zip(data, tickers=["aapl"])  # case-insensitive
    assert list(out["accession"]) == ["acc-1"]


def test_parse_one_filing_two_owners_yields_one_row_per_insider() -> None:
    # group filings (e.g. a 10b5-1 trust) report the same transaction for several
    # reporting owners — insider-count signals need one row per insider
    data = _make_zip(
        [_sub("acc-1", "05-FEB-2020", "4", "AAPL")],
        [_trans("acc-1", "03-FEB-2020", "P", "100", "310", "A")],
        [_owner("acc-1", "0000000001", "DOE JANE"), _owner("acc-1", "0000000002", "ROE RICK")],
    )
    out = parse_form345_zip(data)
    assert sorted(out["insider_cik"]) == ["0000000001", "0000000002"]


# ---- store --------------------------------------------------------------------


def _rec(
    acc: str,
    ticker: str,
    insider: str,
    filed: str,
    traded: str,
    code: str,
    shares: float,
    price: float = 100.0,
    form: str = "4",
) -> dict:
    return {
        "accession": acc,
        "ticker": ticker,
        "issuer_cik": "0000001111",
        "insider_cik": insider,
        "insider_name": f"INSIDER {insider}",
        "form_type": form,
        "filing_date": pd.Timestamp(filed, tz="UTC"),
        "transaction_date": pd.Timestamp(traded, tz="UTC"),
        "code": code,
        "shares": float(shares),
        "price": float(price),
        "acquired_disposed": "A" if code == "P" else "D",
    }


def test_store_write_is_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.data.insider.store import InsiderStore

    store = InsiderStore(root=tmp_path)
    batch = pd.DataFrame(
        [_rec("acc-1", "AAPL", "0000000001", "2020-02-05", "2020-02-03", "P", 100)]
    )
    assert store.write(batch) == 1
    store.write(batch)  # re-ingesting the same quarter must not duplicate
    assert len(store.read()) == 1


def test_store_read_filters_tickers_and_latest_filing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.data.insider.store import InsiderStore

    store = InsiderStore(root=tmp_path)
    assert store.latest_filing() is None
    store.write(
        pd.DataFrame(
            [
                _rec("acc-1", "AAPL", "0000000001", "2020-02-05", "2020-02-03", "P", 100),
                _rec("acc-2", "MSFT", "0000000002", "2020-03-09", "2020-03-06", "S", 50),
            ]
        )
    )
    assert list(store.read(tickers=["AAPL"])["ticker"]) == ["AAPL"]
    assert store.latest_filing() == pd.Timestamp("2020-03-09", tz="UTC")


# ---- pit: amendments -----------------------------------------------------------


def test_amendment_overrides_original_event() -> None:
    from quant.data.insider.pit import apply_amendments

    records = pd.DataFrame(
        [
            _rec("acc-1", "AAPL", "0000000001", "2020-02-05", "2020-02-03", "P", 100),
            # 4/A filed later corrects the same event (same issuer/insider/date/code)
            _rec("acc-9", "AAPL", "0000000001", "2020-02-20", "2020-02-03", "P", 120, form="4/A"),
        ]
    )
    out = apply_amendments(records)
    assert len(out) == 1
    assert out.iloc[0]["accession"] == "acc-9"
    assert out.iloc[0]["shares"] == 120.0


def test_amendment_leaves_unrelated_events_alone() -> None:
    from quant.data.insider.pit import apply_amendments

    records = pd.DataFrame(
        [
            _rec("acc-1", "AAPL", "0000000001", "2020-02-05", "2020-02-03", "P", 100),
            # different insider, and a different transaction date for the same insider
            _rec("acc-2", "AAPL", "0000000002", "2020-02-05", "2020-02-03", "P", 50),
            _rec("acc-3", "AAPL", "0000000001", "2020-03-05", "2020-03-03", "P", 10),
            _rec("acc-9", "AAPL", "0000000001", "2020-02-20", "2020-02-03", "P", 120, form="4/A"),
        ]
    )
    out = apply_amendments(records)
    assert sorted(out["accession"]) == ["acc-2", "acc-3", "acc-9"]


def test_amendment_keeps_all_rows_of_winning_filing() -> None:
    # a corrected filing can carry several line items for the same key (two lots
    # bought the same day) — the winner's rows survive as a group
    from quant.data.insider.pit import apply_amendments

    records = pd.DataFrame(
        [
            _rec("acc-1", "AAPL", "0000000001", "2020-02-05", "2020-02-03", "P", 100),
            _rec("acc-9", "AAPL", "0000000001", "2020-02-20", "2020-02-03", "P", 70, form="4/A"),
            _rec(
                "acc-9",
                "AAPL",
                "0000000001",
                "2020-02-20",
                "2020-02-03",
                "P",
                50,
                price=99.0,
                form="4/A",
            ),
        ]
    )
    out = apply_amendments(records)
    assert list(out["accession"].unique()) == ["acc-9"]
    assert sorted(out["shares"]) == [50.0, 70.0]


# ---- pit: routine traders (Cohen-Malloy-Pomorski 2012) --------------------------


def test_routine_insider_trades_are_dropped() -> None:
    # same insider trades in January three consecutive years -> the third January
    # trade (and later same-month trades) is routine and carries no information
    from quant.data.insider.pit import drop_routine_trades

    rows = [
        _rec("a1", "AAPL", "0000000001", "2017-01-10", "2017-01-09", "P", 100),
        _rec("a2", "AAPL", "0000000001", "2018-01-11", "2018-01-10", "P", 100),
        _rec("a3", "AAPL", "0000000001", "2019-01-12", "2019-01-11", "P", 100),
        _rec("a4", "AAPL", "0000000001", "2020-01-13", "2020-01-12", "P", 100),
    ]
    out = drop_routine_trades(pd.DataFrame(rows))
    # 2017/2018 kept (history still building); 2019 is the 3rd consecutive same-month
    # January trade -> routine; 2020 likewise
    assert sorted(out["accession"]) == ["a1", "a2"]


def test_opportunistic_insider_is_kept() -> None:
    from quant.data.insider.pit import drop_routine_trades

    rows = [
        _rec("a1", "AAPL", "0000000001", "2017-01-10", "2017-01-09", "P", 100),
        _rec("a2", "AAPL", "0000000001", "2018-06-11", "2018-06-10", "P", 100),
        _rec("a3", "AAPL", "0000000001", "2019-03-12", "2019-03-11", "P", 100),
        _rec("a4", "AAPL", "0000000001", "2020-01-13", "2020-01-12", "P", 100),
    ]
    out = drop_routine_trades(pd.DataFrame(rows))
    assert len(out) == 4  # different months every year -> nothing routine


def test_routine_is_per_insider_per_issuer() -> None:
    from quant.data.insider.pit import drop_routine_trades

    rows = [  # insider 1 routine on AAPL; same months on MSFT by insider 2 stay
        _rec("a1", "AAPL", "0000000001", "2017-01-10", "2017-01-09", "P", 100),
        _rec("a2", "AAPL", "0000000001", "2018-01-11", "2018-01-10", "P", 100),
        _rec("a3", "AAPL", "0000000001", "2019-01-12", "2019-01-11", "P", 100),
        _rec("b3", "MSFT", "0000000002", "2019-01-12", "2019-01-11", "P", 100),
    ]
    out = drop_routine_trades(pd.DataFrame(rows))
    assert sorted(out["accession"]) == ["a1", "a2", "b3"]


# ---- pit: net buyer ratio (the PIT death line) ----------------------------------


def test_trade_is_invisible_until_after_filing_date() -> None:
    from quant.data.insider.pit import net_buyer_ratio

    # trade on Jan 30, filed (accepted) Feb 3 -> a Jan 31 signal must NOT see it
    records = pd.DataFrame(
        [_rec("acc-1", "AAPL", "0000000001", "2020-02-03", "2020-01-30", "P", 100)]
    )
    dates = pd.DatetimeIndex(
        [pd.Timestamp("2020-01-31", tz="UTC"), pd.Timestamp("2020-02-28", tz="UTC")]
    )
    panel = net_buyer_ratio(records, dates)
    assert panel.loc[pd.Timestamp("2020-01-31", tz="UTC"), "AAPL"] == 0.0
    assert panel.loc[pd.Timestamp("2020-02-28", tz="UTC"), "AAPL"] == 1.0


def test_filing_on_signal_date_is_not_yet_tradeable() -> None:
    # acceptance is date-granular (no intraday time in the quarterly TSVs), so a
    # filing dated d becomes tradeable only after d's close: signal at d excludes it
    from quant.data.insider.pit import net_buyer_ratio

    records = pd.DataFrame(
        [_rec("acc-1", "AAPL", "0000000001", "2020-01-31", "2020-01-30", "P", 100)]
    )
    dates = pd.DatetimeIndex([pd.Timestamp("2020-01-31", tz="UTC")])
    panel = net_buyer_ratio(records, dates)
    assert panel.loc[pd.Timestamp("2020-01-31", tz="UTC"), "AAPL"] == 0.0


def test_net_buyer_ratio_counts_insiders_not_shares() -> None:
    from quant.data.insider.pit import net_buyer_ratio

    records = pd.DataFrame(
        [  # 2 buyers (tiny lots) vs 1 seller (huge lot): ratio = (2-1)/3
            _rec("a1", "AAPL", "0000000001", "2020-02-03", "2020-02-01", "P", 10),
            _rec("a2", "AAPL", "0000000002", "2020-02-04", "2020-02-01", "P", 10),
            _rec("a3", "AAPL", "0000000003", "2020-02-05", "2020-02-01", "S", 99999),
        ]
    )
    dates = pd.DatetimeIndex([pd.Timestamp("2020-02-28", tz="UTC")])
    panel = net_buyer_ratio(records, dates)
    assert panel.loc[pd.Timestamp("2020-02-28", tz="UTC"), "AAPL"] == (2 - 1) / 3


def test_net_buyer_ratio_window_expires_old_trades() -> None:
    from quant.data.insider.pit import net_buyer_ratio

    records = pd.DataFrame([_rec("a1", "AAPL", "0000000001", "2020-01-05", "2020-01-03", "P", 10)])
    inside = pd.Timestamp("2020-06-30", tz="UTC")
    outside = pd.Timestamp("2020-08-31", tz="UTC")  # > 6 months after the trade
    panel = net_buyer_ratio(records, pd.DatetimeIndex([inside, outside]), window_months=6)
    assert panel.loc[inside, "AAPL"] == 1.0
    assert panel.loc[outside, "AAPL"] == 0.0


def test_net_buyer_ratio_one_insider_both_sides_nets_out() -> None:
    from quant.data.insider.pit import net_buyer_ratio

    records = pd.DataFrame(
        [  # same insider buys 100 and sells 40 in the window -> net buyer
            _rec("a1", "AAPL", "0000000001", "2020-02-03", "2020-02-01", "P", 100),
            _rec("a2", "AAPL", "0000000001", "2020-02-10", "2020-02-07", "S", 40),
        ]
    )
    dates = pd.DatetimeIndex([pd.Timestamp("2020-02-28", tz="UTC")])
    assert net_buyer_ratio(records, dates).loc[dates[0], "AAPL"] == 1.0


def test_net_buyer_ratio_ignores_non_open_market_codes() -> None:
    from quant.data.insider.pit import net_buyer_ratio

    records = pd.DataFrame(
        [  # option exercise (M), award (A), tax withholding (F) are not conviction trades
            _rec("a1", "AAPL", "0000000001", "2020-02-03", "2020-02-01", "M", 100),
            _rec("a2", "AAPL", "0000000002", "2020-02-03", "2020-02-01", "A", 100),
            _rec("a3", "AAPL", "0000000003", "2020-02-03", "2020-02-01", "F", 100),
        ]
    )
    dates = pd.DatetimeIndex([pd.Timestamp("2020-02-28", tz="UTC")])
    assert net_buyer_ratio(records, dates).loc[dates[0], "AAPL"] == 0.0


# ---- data contract ---------------------------------------------------------------


def test_contract_declares_pit_and_validates_synthetic_sample() -> None:
    from quant.data.contract import load_contract, validate_contract
    from quant.data.insider.base import RECORD_COLS as COLS
    from quant.data.quality import Severity

    contract = load_contract(
        Path(__file__).resolve().parents[1] / "config" / "data_contracts" / "us_insider_form4.yaml"
    )
    assert contract.id == "us.insider_form4"
    assert contract.pit is True
    assert contract.stage == "raw"
    # the misuse warning must be written down where the next reader will see it
    assert "transaction" in contract.notes.lower() and "lookahead" in contract.notes.lower()

    rows = [
        _rec(f"acc-{i}", "AAPL", f"{i:010d}", "2020-02-05", "2020-02-03", "P", 100)
        for i in range(300)
    ]
    sample = pd.DataFrame(rows)[COLS]
    verdict = validate_contract(contract, sample, check_coverage_start=False)
    assert verdict.verdict is Severity.OK


# ---- archiver helpers ------------------------------------------------------------


def test_quarter_range_spans_year_boundary() -> None:
    from scripts.form4_archive import quarter_range

    assert quarter_range("2019q3", "2020q2") == ["2019q3", "2019q4", "2020q1", "2020q2"]
    assert quarter_range("2020q1", "2020q1") == ["2020q1"]
