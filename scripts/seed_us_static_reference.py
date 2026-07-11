"""Seed the US static reference table — real shares outstanding + sector per S&P 500 name.

F1's ``size`` exposure needs a per-name ``ln(market cap)`` and the ``sector`` dummies need a
``{ticker: sector}`` map. Neither is derivable from bars, and this repo's paid EODHD tier
returns 403 on ``/api/fundamentals`` (SharesStats / GicSector are upstream of the plan). The
one reachable *free* real source of both is Yahoo's ``quoteSummary`` — but yfinance's default
``curl_cffi`` transport does **not** honour the sandbox's ``HTTPS_PROXY`` (it SSL-resets), so
we hit the JSON endpoint directly with ``requests`` (which does), after the cookie+crumb
handshake Yahoo now requires.

The table is deliberately **static / non-PIT**: F1's ``size`` uses only the cross-sectional
*rank* of ``ln(market cap)``, which is insensitive to a share count's modest time drift, so a
single present-day snapshot over history leaks no future information (documented on
``style_exposures(size=...)``). Sector is likewise near-constant per name. A name Yahoo has
purged (true bankruptcies, old tickers) resolves to NaN shares / empty sector — never guessed;
downstream that name simply gets NaN size and 0 in every sector dummy, exactly the honest
degradation ``style_exposures`` already handles.

Usage::

    uv run python scripts/seed_us_static_reference.py                 # full PIT universe
    uv run python scripts/seed_us_static_reference.py --limit 25       # smoke: first 25 names
    uv run python scripts/seed_us_static_reference.py --tickers AAPL,MSFT

Output: ``market_data/reference/us_static_shares_gics.csv`` with columns
``ticker,shares_outstanding,sector,source,as_of``. The run is **resumable** — already-resolved
tickers (non-null shares *or* sector) are skipped on a re-run — and gently rate-limited to stay
under Yahoo's per-IP throttle.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime

import pandas as pd
import requests

from quant.config import PROJECT_ROOT
from quant.data.universe import SP500Universe, _yahoo_code

_OUT = PROJECT_ROOT / "market_data" / "reference" / "us_static_shares_gics.csv"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_QS = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{code}"


def _new_session() -> tuple[requests.Session, str]:
    """A requests session primed with Yahoo's cookie + crumb (curl_cffi-free, proxy-honouring)."""
    s = requests.Session()
    s.headers.update({"User-Agent": _UA, "Accept": "*/*"})
    s.get("https://fc.yahoo.com", timeout=20)  # 404, but sets the consent cookie
    crumb = s.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20).text.strip()
    return s, crumb


def _fetch_one(
    session: requests.Session, crumb: str, ticker: str
) -> tuple[float | None, str | None]:
    """(sharesOutstanding, sector) for one ticker, or (None, None) if Yahoo has no profile."""
    code = _yahoo_code(ticker)
    resp = session.get(
        _QS.format(code=code),
        params={
            "modules": "assetProfile,defaultKeyStatistics,summaryDetail",
            "crumb": crumb,
        },
        timeout=20,
    )
    if resp.status_code != 200:
        return None, None
    result = (resp.json().get("quoteSummary") or {}).get("result") or []
    if not result:
        return None, None
    node = result[0]
    sector = (node.get("assetProfile") or {}).get("sector") or None
    stats = node.get("defaultKeyStatistics") or {}
    shares_raw = (stats.get("sharesOutstanding") or {}).get("raw")
    shares = float(shares_raw) if shares_raw else None
    return shares, sector


def _load_existing() -> pd.DataFrame:
    if _OUT.exists():
        return pd.read_csv(_OUT).set_index("ticker")
    return pd.DataFrame(columns=["shares_outstanding", "sector", "source", "as_of"]).rename_axis(
        "ticker"
    )


def seed(tickers: list[str], *, pause: float = 0.6, reprime_every: int = 200) -> pd.DataFrame:
    """Resolve shares + sector for ``tickers``, merging into (and returning) the on-disk table."""
    table = _load_existing()
    session, crumb = _new_session()
    as_of = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    done = resolved = 0

    for ticker in tickers:
        already = ticker in table.index and (
            pd.notna(table.loc[ticker, "shares_outstanding"])
            or isinstance(table.loc[ticker, "sector"], str)
        )
        if already:
            continue
        try:
            shares, sector = _fetch_one(session, crumb, ticker)
        except (requests.RequestException, ValueError) as exc:  # transient / parse — re-prime once
            print(f"  {ticker}: retry after error ({type(exc).__name__})", file=sys.stderr)
            time.sleep(2.0)
            session, crumb = _new_session()
            try:
                shares, sector = _fetch_one(session, crumb, ticker)
            except (requests.RequestException, ValueError):
                shares, sector = None, None

        table.loc[ticker, "shares_outstanding"] = shares
        table.loc[ticker, "sector"] = sector
        table.loc[ticker, "source"] = "yahoo:quoteSummary"
        table.loc[ticker, "as_of"] = as_of
        done += 1
        if shares is not None or sector is not None:
            resolved += 1

        if done % 25 == 0:
            table.sort_index().to_csv(_OUT)  # checkpoint — resumable if interrupted
            print(f"  … {done} fetched, {resolved} resolved (checkpoint saved)", file=sys.stderr)
        if done % reprime_every == 0:
            session, crumb = _new_session()  # refresh crumb before Yahoo ages it out
        time.sleep(pause)

    table.sort_index().to_csv(_OUT)
    print(
        f"done: {done} newly fetched, {resolved} resolved, "
        f"{len(table)} rows total -> {_OUT.relative_to(PROJECT_ROOT)}"
    )
    return table


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, default=None, help="only the first N PIT tickers (smoke)")
    p.add_argument("--tickers", type=str, default=None, help="comma-separated explicit ticker list")
    p.add_argument("--pause", type=float, default=0.6, help="seconds between Yahoo calls")
    return p.parse_args(argv)


def main(argv: list[str]) -> None:
    args = _parse_args(argv)
    if args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    else:
        uni = SP500Universe()
        # full PIT universe: every ticker that was ever an S&P 500 member
        tickers = sorted(
            set(uni.tickers_in_range("1995-01-01", datetime.now(tz=UTC).strftime("%Y-%m-%d")))
        )
        if args.limit:
            tickers = tickers[: args.limit]
    print(f"seeding shares/GICS for {len(tickers)} tickers via Yahoo quoteSummary")
    seed(tickers, pause=args.pause)


if __name__ == "__main__":
    main(sys.argv[1:])
