"""Money helpers. Amounts are stored as integer cents to avoid float drift."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# A money amount with exactly two decimals, optionally with thousands separators,
# a euro sign and a leading minus, e.g. "€1,234.56", "-12.00", "4166.67".
MONEY_RE = re.compile(r"-?€?\s?-?\d{1,3}(?:,\d{3})*\.\d{2}(?!\d)|-?€?\s?-?\d+\.\d{2}(?!\d)")


def to_cents(value: str | float | int | Decimal) -> int:
    """Parse '€1,234.56' / 1234.56 / Decimal into integer cents."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value * 100
    text = str(value).strip().replace("€", "").replace(",", "").replace(" ", "")
    if text.startswith("(") and text.endswith(")"):  # accounting negative
        text = "-" + text[1:-1]
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a money amount: {value!r}") from exc
    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def fmt(cents: int | None, currency: str = "EUR") -> str:
    """Format cents as a euro string, e.g. 123456 -> '€1,234.56'."""
    if cents is None:
        return "-"
    symbol = "€" if currency.upper() == "EUR" else f"{currency} "
    sign = "-" if cents < 0 else ""
    return f"{sign}{symbol}{abs(cents) / 100:,.2f}"
