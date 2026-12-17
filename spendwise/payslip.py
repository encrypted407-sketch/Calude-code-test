"""Parse Irish payslip PDFs (ePayslip and similar layouts) with pdfplumber.

Irish payslips list each item with a "This Period" amount followed by a
"Year To Date" amount on the same line, e.g.::

    Gross Pay        4,166.67    41,666.70
    PAYE               512.30     5,123.00

The parser works line by line on the extracted text and takes the FIRST money
amount on a matching line (this period). Lines that look like reference data
rather than deductions (tax credits, cut-off points, PRSI class, employer
pension contributions, ...) are skipped.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pdfplumber

from .files import archive_file, list_inbox, sha256_file
from .money import MONEY_RE, to_cents


class PayslipParseError(ValueError):
    pass


@dataclass
class Payslip:
    pay_date: date
    gross: int  # all amounts in cents
    net: int
    paye: int = 0
    usc: int = 0
    prsi: int = 0
    pension: int = 0
    employer: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def deductions(self) -> int:
        return self.paye + self.usc + self.prsi + self.pension


# Lines containing any of these are never treated as an amount for a field.
_SKIP = re.compile(
    r"credit|cut[\s-]*off|srcop|\brate\b|\bclass\b|\bband\b|\bref\b|reference|\bno\.?\b|number|"
    r"taxable|employer'?s?\s+(?:prsi|pension|contrib)|\ber\s+(?:prsi|pension)|insurable",
    re.IGNORECASE,
)

_FIELDS: dict[str, list[re.Pattern[str]]] = {
    "gross": [re.compile(p, re.I) for p in (
        r"^\s*(?:total\s+)?gross\s*(?:pay|earnings|wages)?\b",
        r"^\s*total\s+(?:payments|earnings)\b",
    )],
    "net": [re.compile(p, re.I) for p in (
        r"^\s*(?:total\s+)?net\s*(?:pay|wages|amount|salary)?\b",
        r"^\s*amount\s+paid\b",
        r"^\s*take[\s-]*home\b",
    )],
    "paye": [re.compile(p, re.I) for p in (r"^\s*(?:paye|income\s+tax)\b", r"^\s*tax\s+deducted\b")],
    "usc": [re.compile(p, re.I) for p in (r"^\s*usc\b", r"^\s*universal\s+social\s+charge\b")],
    "prsi": [re.compile(p, re.I) for p in (r"^\s*(?:ee\s+|employee\s+)?prsi\b(?:\s*ee\b)?",)],
    "pension": [re.compile(p, re.I) for p in (
        r"^\s*(?:ee\s+|employee\s+)?pension\b",
        r"^\s*(?:prsa|avc|superannuation)\b",
    )],
}

_DATE_LABEL = re.compile(
    r"(?:pay(?:ment)?\s*date|date\s+(?:paid|of\s+payment)|paid\s+on|process(?:ing)?\s+date)\s*[:\-]?\s*(.+)",
    re.IGNORECASE,
)
_PERIOD_END = re.compile(r"(?:period\s+end(?:ing)?|pay\s+period\s+to)\s*[:\-]?\s*(.+)", re.IGNORECASE)
_EMPLOYER = re.compile(r"^\s*(?:employer|company)(?:\s+name)?\s*[:\-]\s*(.+?)\s*$", re.IGNORECASE)

_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y-%m-%d",
                 "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d %b %y")
_DATE_TOKEN = re.compile(
    r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{1,2}[\s\-][A-Za-z]{3,9}[\s\-]\d{2,4}"
)


def parse_date(text: str) -> date | None:
    """Find and parse the first date in `text`. Irish dates are day-first."""
    m = _DATE_TOKEN.search(text)
    if not m:
        return None
    token = m.group(0)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            continue
    return None


def _first_amount(line: str, label_end: int) -> int | None:
    m = MONEY_RE.search(line, label_end)
    return to_cents(m.group(0)) if m else None


def parse_payslip_text(text: str) -> Payslip:
    """Extract payslip fields from text. Raises PayslipParseError if essentials are missing."""
    values: dict[str, int] = {}
    pay_date: date | None = None
    period_end: date | None = None
    employer: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if pay_date is None and (m := _DATE_LABEL.search(line)):
            pay_date = parse_date(m.group(1))
        if period_end is None and (m := _PERIOD_END.search(line)):
            period_end = parse_date(m.group(1))
        if employer is None and (m := _EMPLOYER.match(line)):
            employer = m.group(1)
        if _SKIP.search(line):
            continue
        for name, patterns in _FIELDS.items():
            if name in values:
                continue
            for pat in patterns:
                m = pat.search(line)
                if m:
                    amount = _first_amount(line, m.end())
                    if amount is not None:
                        values[name] = abs(amount)
                    break
            if name in values:
                break  # one field per line

    warnings: list[str] = []
    if pay_date is None and period_end is not None:
        pay_date = period_end
        warnings.append("no pay date found; used pay period end date")
    missing = [n for n, v in (("pay date", pay_date), ("gross pay", values.get("gross")),
                              ("net pay", values.get("net"))) if v is None]
    if missing:
        raise PayslipParseError(f"could not find {', '.join(missing)}")

    slip = Payslip(
        pay_date=pay_date,  # type: ignore[arg-type]
        gross=values["gross"],
        net=values["net"],
        paye=values.get("paye", 0),
        usc=values.get("usc", 0),
        prsi=values.get("prsi", 0),
        pension=values.get("pension", 0),
        employer=employer,
        warnings=warnings,
    )
    for name in ("paye", "usc", "prsi"):
        if name not in values:
            slip.warnings.append(f"no {name.upper()} line found; recorded as €0.00")
    if slip.net > slip.gross:
        raise PayslipParseError("net pay is larger than gross pay - layout not understood")
    unexplained = slip.gross - slip.deductions - slip.net
    if unexplained < 0:
        slip.warnings.append("deductions exceed gross minus net - check the extracted values")
    return slip


def extract_pdf_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def parse_payslip_pdf(path: Path) -> Payslip:
    text = extract_pdf_text(path)
    if not text.strip():
        raise PayslipParseError("PDF has no text layer (scanned image?)")
    return parse_payslip_text(text)


@dataclass
class ImportResult:
    imported: list[tuple[str, Payslip]] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)


def import_payslips(conn: sqlite3.Connection, inbox: Path, archive: Path) -> ImportResult:
    """Parse every PDF in `inbox`, store new payslips, and archive processed files.

    Duplicates (same file, or same pay date + gross + net) are skipped and moved to
    `archive/duplicates`. Files that fail to parse stay in the inbox.
    """
    result = ImportResult()
    for path in list_inbox(inbox, {".pdf"}):
        digest = sha256_file(path)
        if conn.execute("SELECT 1 FROM payslips WHERE file_hash = ?", (digest,)).fetchone():
            archive_file(path, archive / "duplicates")
            result.duplicates.append(path.name)
            continue
        try:
            slip = parse_payslip_pdf(path)
        except Exception as exc:  # PayslipParseError, or assorted pdfplumber errors
            result.failed.append((path.name, str(exc)))
            continue
        try:
            with conn:
                conn.execute(
                    "INSERT INTO payslips (pay_date, gross, net, paye, usc, prsi, pension, employer,"
                    " source_file, file_hash) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (slip.pay_date.isoformat(), slip.gross, slip.net, slip.paye, slip.usc, slip.prsi,
                     slip.pension, slip.employer, path.name, digest),
                )
        except sqlite3.IntegrityError:
            archive_file(path, archive / "duplicates")
            result.duplicates.append(path.name)
            continue
        archive_file(path, archive)
        result.imported.append((path.name, slip))
    return result
