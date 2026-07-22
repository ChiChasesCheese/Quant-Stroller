"""Crypto option instrument — lossless Deribit-name ↔ structured contract mapping.

Phase qs-cob0 (spec 2026-07-22-crypto-options-book-design): the option is the one
genuinely new primitive in the four-ABC stack. ``Symbol`` already reserves ``kind =
"option"`` and carries the code verbatim, so a crypto option is

    crypto.option.BTC-28MAR25-100000-C
                  └── underlying ─┘└ expiry ┘└ strike ┘└ right

where the code half mirrors Deribit's instrument name exactly, so the round-trip to the
venue is lossless. This module is pure (parse / format / round-trip) and unit-tested; it
does not touch the market registry or any data source — the ``crypto.option`` market yaml
and the chain adapter are separate, fornax-gated phases (qs-cob1). Deribit expiries settle
at 08:00 UTC on the named date; only the date is modelled here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from quant.core.symbols import Symbol

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}  # fmt: skip
_MONTH_NAMES = {v: k for k, v in _MONTHS.items()}


@dataclass(frozen=True, slots=True)
class OptionContract:
    """A crypto option: underlying, expiry date, strike, and call/put.

    ``deribit_name`` round-trips through :func:`parse_option_code`; ``to_symbol`` wraps it
    as a ``crypto.option.*`` :class:`~quant.core.symbols.Symbol`."""

    underlying: str
    expiry: date
    strike: float
    is_call: bool

    @property
    def right(self) -> str:
        """Canonical ``"C"`` (call) / ``"P"`` (put)."""
        return "C" if self.is_call else "P"

    @property
    def deribit_name(self) -> str:
        """The Deribit instrument name, e.g. ``BTC-28MAR25-100000-C``.

        Day is unpadded and month upper-cased (Deribit convention); an integral strike is
        emitted without a decimal point so it round-trips to the venue string exactly."""
        d = self.expiry
        expiry = f"{d.day}{_MONTH_NAMES[d.month]}{d.year % 100:02d}"
        strike = int(self.strike) if float(self.strike).is_integer() else self.strike
        return f"{self.underlying}-{expiry}-{strike}-{self.right}"

    @property
    def symbol_code(self) -> str:
        """The ``Symbol`` code half — identical to :attr:`deribit_name`."""
        return self.deribit_name

    def to_symbol(self) -> Symbol:
        """Wrap as a ``crypto.option.<deribit_name>`` Symbol."""
        return Symbol(market="crypto", kind="option", code=self.deribit_name)


def _parse_expiry(token: str) -> date:
    """``28MAR25`` -> ``date(2025, 3, 28)``. 2-digit year is 2000-based (Deribit's epoch)."""
    token = token.upper()
    mon = next((m for m in _MONTHS if m in token), None)
    if mon is None:
        raise ValueError(f"no month in expiry token {token!r}")
    day_str, _, year_str = token.partition(mon)
    if not (day_str.isdigit() and year_str.isdigit() and len(year_str) == 2):
        raise ValueError(f"bad expiry token {token!r}; expected e.g. '28MAR25'")
    day = int(day_str)
    try:
        return date(2000 + int(year_str), _MONTHS[mon], day)
    except ValueError as exc:  # e.g. day 31 of a 30-day month
        raise ValueError(f"invalid expiry date in {token!r}: {exc}") from exc


def parse_option_code(code: str) -> OptionContract:
    """Parse a Deribit option code (the ``Symbol`` code half) into an :class:`OptionContract`.

    ``BTC-28MAR25-100000-C`` -> ``OptionContract("BTC", date(2025,3,28), 100000.0, True)``.
    Raises ``ValueError`` on any malformed input (wrong field count, bad month/date, non-
    numeric strike, right not C/P) — mirrors :meth:`Symbol.parse`'s strictness."""
    parts = code.split("-")
    if len(parts) != 4:
        raise ValueError(
            f"invalid option code {code!r}; expected "
            "'<underlying>-<expiry>-<strike>-<C|P>' e.g. 'BTC-28MAR25-100000-C'"
        )
    underlying, expiry_tok, strike_tok, right_tok = parts
    if not underlying:
        raise ValueError(f"empty underlying in option code {code!r}")
    right = right_tok.upper()
    if right not in ("C", "P"):
        raise ValueError(f"right must be 'C' or 'P' in {code!r}, got {right_tok!r}")
    try:
        strike = float(strike_tok)
    except ValueError as exc:
        raise ValueError(f"non-numeric strike {strike_tok!r} in {code!r}") from exc
    if strike <= 0:
        raise ValueError(f"strike must be positive in {code!r}, got {strike}")
    return OptionContract(
        underlying=underlying,
        expiry=_parse_expiry(expiry_tok),
        strike=strike,
        is_call=(right == "C"),
    )


def parse_option_symbol(symbol: Symbol) -> OptionContract:
    """Parse a ``crypto.option.*`` :class:`Symbol` into its :class:`OptionContract`."""
    if symbol.market_full != "crypto.option":
        raise ValueError(f"not a crypto.option symbol: {symbol}")
    return parse_option_code(symbol.code)
