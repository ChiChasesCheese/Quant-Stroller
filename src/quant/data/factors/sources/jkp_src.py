"""JKPFactorSource — the Jensen-Kelly-Pedersen (2023) 131-factor library.

This is the large-scale factor vendor the paper (Lehnherr-Mehta-Nagel 2025) uses
for its high-dimensional experiments (1,572-18,209 managed portfolios). The JKP
"Global Factor Data" hosts one long-short factor-return series per characteristic
per country, on S3:

    analysis/[<country>]_[<characteristic>]_[<freq>]_[<weighting>].csv

The **bucket listing is public** (so :meth:`list_characteristics` works and the
integration is real and testable), but the per-factor return files for the USA are
**entitlement-gated** (CRSP licensing) and return HTTP 403 anonymously — you get
them through WRDS or the terms-accepted download on jkpfactors.com. Off-entitlement
:meth:`fetch` raises :class:`JKPUnavailableError` (the same "paved-but-dormant"
pattern as the repo's ``EODHDIndicatorSource`` / ``RawUnavailableError``): the
adapter is wired and correct, and flips on wherever the data is reachable (fornax /
WRDS / a credentialed session) without any engine change.

Canonical ids are the JKP characteristic short-names verbatim (``ret_12_1``,
``qmj``, ``value``, ...), discovered from the bucket — not re-listed here — so the
factor universe tracks JKP rather than a hard-coded copy that would rot."""

from __future__ import annotations

import io
import re
from datetime import datetime
from urllib.parse import quote

import pandas as pd
import requests

from quant.core.clock import to_utc
from quant.data.factors.base import FACTOR_COLS, FactorReturnSource, empty_factors

_S3 = "https://jkpfactors.s3.amazonaws.com"
_TIMEOUT = 30
# JKP per-factor files carry the long-short spread return under one of these headers
# (case-insensitive); the first present wins. Documented from the JKP data schema.
_RET_COLS = ("ret", "ret_vw_cap", "ret_vw", "ret_ew", "retadj")


class JKPUnavailableError(RuntimeError):
    """A JKP factor file exists but the current session is not entitled to read it.

    JKP gates the CRSP-derived USA return files (HTTP 403 anonymously); reach them
    via WRDS or the terms-accepted jkpfactors.com download. Raised so enabling the
    data later (on fornax / with credentials) is a config change, not a new
    integration."""


def _key(country: str, characteristic: str, weighting: str, freq: str = "monthly") -> str:
    return f"analysis/[{country}]_[{characteristic}]_[{freq}]_[{weighting}].csv"


class JKPFactorSource(FactorReturnSource):
    """Fetch monthly long-short factor returns from the JKP Global Factor Data.

    ``country`` / ``weighting`` pick the JKP slice (default USA, cap-weighted VW —
    the paper's convention). Reads are entitlement-gated (see module docstring)."""

    name = "jkp"

    def __init__(
        self,
        country: str = "usa",
        weighting: str = "vw_cap",
        *,
        base_url: str = _S3,
        session: requests.Session | None = None,
    ) -> None:
        self.country = country
        self.weighting = weighting
        self.base_url = base_url.rstrip("/")
        self._session = session

    def _get(self, url: str) -> requests.Response:
        getter = self._session.get if self._session is not None else requests.get
        return getter(url, timeout=_TIMEOUT, headers={"User-Agent": "Mozilla/5.0"})

    def list_characteristics(self) -> list[str]:
        """The characteristic universe available for this country/weighting (public listing)."""
        chars: list[str] = []
        token: str | None = None
        prefix = f"analysis/[{self.country}]_"
        pat = re.compile(
            rf"analysis/\[{re.escape(self.country)}\]_\[(.+?)\]_\[monthly\]_"
            rf"\[{re.escape(self.weighting)}\]\.csv"
        )
        for _ in range(40):  # bounded pagination
            url = f"{self.base_url}/?list-type=2&prefix={quote(prefix)}&max-keys=1000"
            if token:
                url += "&continuation-token=" + quote(token)
            resp = self._get(url)
            resp.raise_for_status()
            for k in re.findall(r"<Key>([^<]+)</Key>", resp.text):
                m = pat.match(k)
                if m is not None:
                    chars.append(m.group(1))
            nxt = re.findall(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", resp.text)
            if not nxt:
                break
            token = nxt[0]
        return sorted(set(chars))

    @staticmethod
    def _extract(text: str) -> pd.DataFrame:
        """Parse one JKP analysis CSV to ``[date, ret]`` (decimal). Schema-tolerant."""
        df = pd.read_csv(io.StringIO(text))
        lower = {c.lower(): c for c in df.columns}
        if "date" not in lower:
            return pd.DataFrame(columns=["date", "ret"])
        ret_col = next((lower[c] for c in _RET_COLS if c in lower), None)
        if ret_col is None:
            return pd.DataFrame(columns=["date", "ret"])
        dates = pd.to_datetime(df[lower["date"]], utc=True) + pd.offsets.MonthEnd(0)
        out = pd.DataFrame(
            {"date": dates, "ret": pd.to_numeric(df[ret_col], errors="coerce")}
        ).dropna()
        return out

    def fetch(
        self,
        factor_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        start_ts, end_ts = to_utc(pd.Timestamp(start)), to_utc(pd.Timestamp(end))
        frames: list[pd.DataFrame] = []
        for fid in factor_ids:
            url = f"{self.base_url}/{quote(_key(self.country, fid, self.weighting))}"
            resp = self._get(url)
            if resp.status_code in (401, 403):
                raise JKPUnavailableError(
                    f"JKP factor {fid!r} ([{self.country}]/{self.weighting}) is entitlement-gated "
                    f"(HTTP {resp.status_code}); read it via WRDS or a terms-accepted "
                    f"jkpfactors.com download. See quant.data.factors.sources.jkp_src."
                )
            if resp.status_code == 404:
                continue  # unknown characteristic for this slice — skip
            resp.raise_for_status()
            recs = self._extract(resp.text)
            recs = recs[(recs["date"] >= start_ts) & (recs["date"] <= end_ts)]
            if recs.empty:
                continue
            frames.append(recs.assign(factor_id=fid)[FACTOR_COLS])
        if not frames:
            return empty_factors()
        return (
            pd.concat(frames, ignore_index=True)
            .sort_values(["factor_id", "date"])
            .reset_index(drop=True)
        )
