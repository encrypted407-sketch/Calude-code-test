"""Bank statement CSV import with de-duplication against receipts and manual entries.

Column names are auto-detected for common Irish bank exports (AIB, Bank of
Ireland, PTSB, Revolut, N26, ...) and can be overridden in config.yaml under
`bank_csv`. Only money going OUT is imported as spending - income comes from
payslips, so credits are ignored to avoid double counting salary.
"""

from __future__ import annotations

import csv
import hashlib
import io
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import Config
from .money import to_cents

_CANDIDATES = {
    "date": ["date", "transaction date", "posted transactions date", "started date", "completed date",
             "posting date", "booking date", "value date", "posted date"],
    "description": ["description", "details", "description1", "narrative", "merchant", "payee",
                    "transaction description", "transaction details", "counterparty"],
    "amount": ["amount", "transaction amount", "amount (eur)", "amount(eur)"],
    "debit": ["debit", "debit amount", "money out", "paid out", "withdrawals", "out"],
    "credit": ["credit", "credit amount", "money in", "paid in", "lodgements", "in"],
}
_DATE_FORMATS = ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d-%b-%Y", "%d.%m.%Y",
                 "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M")


class BankCSVError(ValueError):
    pass


@dataclass
class BankImportResult:
    imported: int = 0
    matched: list[tuple[str, int, str]] = field(default_factory=list)  # (description, cents, matched merchant)
    already_imported: int = 0
    skipped_credits: int = 0
    skipped_other: int = 0


def _find_column(headers: list[str], key: str, override: str | None) -> str | None:
    lookup = {h.strip().lower(): h for h in headers if h}
    if override:
        if override.strip().lower() not in lookup:
            raise BankCSVError(f"column '{override}' (bank_csv.{key}_column) not in CSV header: {headers}")
        return lookup[override.strip().lower()]
    for cand in _CANDIDATES[key]:
        if cand in lookup:
            return lookup[cand]
    return None


def _parse_date(text: str, fmt: str | None) -> date:
    text = text.strip()
    for f in ([fmt] if fmt else _DATE_FORMATS):
        try:
            return datetime.strptime(text, f).date()
        except ValueError:
            continue
    raise BankCSVError(f"unrecognised date '{text}' (set bank_csv.date_format in config.yaml)")


def _read(path: Path) -> list[dict[str, str]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def _find_receipt_match(conn: sqlite3.Connection, day: date, cents: int, window: int) -> sqlite3.Row | None:
    """An unmatched receipt/manual entry with the same amount within +/- window days."""
    return conn.execute(
        "SELECT t.id, coalesce(t.merchant, t.description) AS label FROM transactions t"
        " WHERE t.source IN ('receipt', 'manual') AND t.amount = ? AND t.date BETWEEN ? AND ?"
        " AND NOT EXISTS (SELECT 1 FROM transactions b WHERE b.matched_to = t.id)"
        " ORDER BY abs(julianday(t.date) - julianday(?)) LIMIT 1",
        (cents, (day - timedelta(days=window)).isoformat(), (day + timedelta(days=window)).isoformat(),
         day.isoformat()),
    ).fetchone()


def import_bank_csv(conn: sqlite3.Connection, cfg: Config, path: Path) -> BankImportResult:
    opts = cfg.bank_csv
    rows = _read(path)
    if not rows:
        return BankImportResult()
    headers = list(rows[0].keys())
    col = {k: _find_column(headers, k, opts.get(f"{k}_column")) for k in _CANDIDATES}
    if not col["date"] or not col["description"]:
        raise BankCSVError(f"{path.name}: could not find date/description columns in {headers}")
    if not col["amount"] and not col["debit"]:
        raise BankCSVError(f"{path.name}: need an amount column or a debit column in {headers}")
    positive_is_spend = str(opts.get("amount_sign", "negative_is_spend")) == "positive_is_spend"
    ignore = [w.lower() for w in opts.get("ignore_keywords") or []]
    window = int(opts.get("match_window_days", 3))
    state_col = next((h for h in headers if h and h.strip().lower() == "state"), None)

    result = BankImportResult()
    seen: Counter[str] = Counter()
    with conn:
        for row in rows:
            desc = (row.get(col["description"]) or "").strip()
            raw_date = (row.get(col["date"]) or "").strip()
            if not raw_date:
                result.skipped_other += 1
                continue
            if state_col and (row.get(state_col) or "").strip().upper() not in ("", "COMPLETED"):
                result.skipped_other += 1  # pending / reverted / declined card payments
                continue
            day = _parse_date(raw_date, opts.get("date_format"))

            cents: int | None = None
            if col["debit"] and (row.get(col["debit"]) or "").strip():
                cents = abs(to_cents(row[col["debit"]]))
            elif col["amount"] and (row.get(col["amount"]) or "").strip():
                value = to_cents(row[col["amount"]])
                cents = value if positive_is_spend else -value
            if cents is None or cents <= 0:
                result.skipped_credits += 1
                continue
            if any(w in desc.lower() for w in ignore):
                result.skipped_other += 1
                continue

            key = f"{day.isoformat()}|{cents}|{desc.lower()}"
            seen[key] += 1  # identical rows in one file (two coffees, same day) are both kept
            bank_hash = hashlib.sha256(f"{key}|{seen[key]}".encode()).hexdigest()
            if conn.execute("SELECT 1 FROM transactions WHERE bank_hash = ?", (bank_hash,)).fetchone():
                result.already_imported += 1
                continue

            match = _find_receipt_match(conn, day, cents, window)
            conn.execute(
                "INSERT INTO transactions (date, amount, merchant, description, category, source, bank_hash, matched_to)"
                " VALUES (?, ?, ?, ?, ?, 'bank', ?, ?)",
                (day.isoformat(), cents, desc, desc, cfg.guess_category(desc) or cfg.default_category,
                 bank_hash, match["id"] if match else None),
            )
            if match:
                result.matched.append((desc, cents, match["label"] or ""))
            else:
                result.imported += 1
    return result
