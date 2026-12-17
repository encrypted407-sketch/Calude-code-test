"""Receipt import (via Claude vision), manual entries, and receipt<->bank matching."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .ai import RECEIPT_SUFFIXES, ClaudeClient, ClaudeFailed, ClaudeUnavailable
from .config import Config
from .files import archive_file, list_inbox, sha256_file
from .money import to_cents


@dataclass
class ReceiptImportResult:
    imported: list[tuple[str, str, int, str]] = field(default_factory=list)  # file, merchant, cents, category
    duplicates: list[str] = field(default_factory=list)
    queued: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    offline_reason: str | None = None


def match_window(cfg: Config) -> int:
    return int(cfg.bank_csv.get("match_window_days", 3))


def link_bank_duplicate(conn: sqlite3.Connection, tx_id: int, tx_date: str, amount: int, window: int) -> int | None:
    """After adding a receipt/manual entry, mark an existing matching bank row as its duplicate."""
    d = date.fromisoformat(tx_date)
    row = conn.execute(
        "SELECT id FROM transactions WHERE source = 'bank' AND matched_to IS NULL AND amount = ?"
        " AND date BETWEEN ? AND ? ORDER BY abs(julianday(date) - julianday(?)) LIMIT 1",
        (amount, (d - timedelta(days=window)).isoformat(), (d + timedelta(days=window)).isoformat(), tx_date),
    ).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE transactions SET matched_to = ? WHERE id = ?", (tx_id, row["id"]))
    return row["id"]


def _queue(conn: sqlite3.Connection, digest: str, path: Path, error: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO queue (file_hash, path, attempts, last_error) VALUES (?, ?, 1, ?)"
            " ON CONFLICT(file_hash) DO UPDATE SET attempts = attempts + 1, last_error = excluded.last_error,"
            " path = excluded.path",
            (digest, str(path), error),
        )


def _resolve_date(raw: str, path: Path, warnings: list[str]) -> str:
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    fallback = date.fromtimestamp(path.stat().st_mtime).isoformat()
    warnings.append(f"{path.name}: no readable date on receipt; used file date {fallback}")
    return fallback


def import_receipts(conn: sqlite3.Connection, cfg: Config, inbox: Path, archive: Path,
                    claude: ClaudeClient) -> ReceiptImportResult:
    result = ReceiptImportResult()
    for path in list_inbox(inbox, RECEIPT_SUFFIXES):
        digest = sha256_file(path)
        if conn.execute("SELECT 1 FROM transactions WHERE file_hash = ?", (digest,)).fetchone():
            with conn:
                conn.execute("DELETE FROM queue WHERE file_hash = ?", (digest,))
            archive_file(path, archive / "duplicates")
            result.duplicates.append(path.name)
            continue
        if result.offline_reason:  # don't hammer the API once it's known to be unavailable
            _queue(conn, digest, path, result.offline_reason)
            result.queued.append(path.name)
            continue
        try:
            data = claude.extract_receipt(path)
        except ClaudeUnavailable as exc:
            result.offline_reason = str(exc)
            _queue(conn, digest, path, str(exc))
            result.queued.append(path.name)
            continue
        except ClaudeFailed as exc:
            with conn:
                conn.execute("DELETE FROM queue WHERE file_hash = ?", (digest,))
            result.failed.append((path.name, str(exc)))
            continue

        if not data.is_receipt:
            result.failed.append((path.name, "does not look like a receipt"))
            continue
        try:
            amount = to_cents(data.total)
        except ValueError:
            amount = 0
        if amount <= 0:
            result.failed.append((path.name, "no total found on receipt"))
            continue
        tx_date = _resolve_date(data.date, path, result.warnings)
        category = cfg.normalise_category(data.category)
        merchant = data.merchant.strip() or "Unknown merchant"
        description = None
        if data.currency and data.currency.upper() != cfg.currency:
            description = f"original currency {data.currency.upper()}"
            result.warnings.append(f"{path.name}: receipt is in {data.currency.upper()}, stored as-is (not converted)")
        items = [{"name": i.name, "amount": i.amount} for i in data.items]
        with conn:
            cur = conn.execute(
                "INSERT INTO transactions (date, amount, merchant, description, category, source, items_json, file_hash)"
                " VALUES (?, ?, ?, ?, ?, 'receipt', ?, ?)",
                (tx_date, amount, merchant, description, category, json.dumps(items), digest),
            )
            link_bank_duplicate(conn, cur.lastrowid, tx_date, amount, match_window(cfg))
            conn.execute("DELETE FROM queue WHERE file_hash = ?", (digest,))
        archive_file(path, archive)
        result.imported.append((path.name, merchant, amount, category))
    return result


def add_manual(conn: sqlite3.Connection, cfg: Config, amount: str, description: str,
               category: str | None = None, on: date | None = None) -> tuple[int, str]:
    """Quick manual entry. Returns (transaction id, category used)."""
    cents = to_cents(amount)
    if cents <= 0:
        raise ValueError("amount must be positive")
    if category:
        cat = category.strip().lower()
        if cat not in cfg.categories:
            raise ValueError(f"unknown category '{category}'. Choose from: {', '.join(cfg.categories)}")
    else:
        cat = cfg.guess_category(description) or cfg.default_category
    tx_date = (on or date.today()).isoformat()
    with conn:
        cur = conn.execute(
            "INSERT INTO transactions (date, amount, merchant, description, category, source)"
            " VALUES (?, ?, NULL, ?, ?, 'manual')",
            (tx_date, cents, description, cat),
        )
        link_bank_duplicate(conn, cur.lastrowid, tx_date, cents, match_window(cfg))
    return cur.lastrowid, cat
