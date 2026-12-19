"""FINRA two-track short data line: semi-monthly short interest (stock) + daily Reg SHO short
volume (flow).

Track A (stock): ``consolidatedShortInterest`` (FINRA Query API, exchange-listed + OTC full
coverage, semi-monthly; settlementDate is published ~T+8 business days later, so PIT alignment
must use the publication date, see
:func:`~quant.data.shortdata.finra.normalize_short_interest`).
Track B (flow): Reg SHO daily CNMS short volume text (limited retention window, so it must be
archived forward).

License (FINRA data terms): internal research only, **no redistribution**; keep the archive
directory gitignored.
"""

from quant.data.shortdata import finra, panels

__all__ = ["finra", "panels"]
