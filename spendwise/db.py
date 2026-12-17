"""SQLite storage. All money columns are integer cents; dates are ISO 'YYYY-MM-DD'."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS payslips (
    id          INTEGER PRIMARY KEY,
    pay_date    TEXT NOT NULL,
    gross       INTEGER NOT NULL,
    net         INTEGER NOT NULL,
    paye        INTEGER NOT NULL DEFAULT 0,
    usc         INTEGER NOT NULL DEFAULT 0,
    prsi        INTEGER NOT NULL DEFAULT 0,
    pension     INTEGER NOT NULL DEFAULT 0,
    employer    TEXT,
    source_file TEXT,
    file_hash   TEXT UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (pay_date, gross, net)
);

CREATE TABLE IF NOT EXISTS transactions (
    id          INTEGER PRIMARY KEY,
    date        TEXT NOT NULL,
    amount      INTEGER NOT NULL,          -- positive cents = money spent
    merchant    TEXT,
    description TEXT,
    category    TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('receipt', 'manual', 'bank')),
    items_json  TEXT,
    file_hash   TEXT,                      -- receipts: sha256 of the file
    bank_hash   TEXT,                      -- bank rows: hash of date|amount|description|n
    matched_to  INTEGER REFERENCES transactions(id),  -- bank row that duplicates a receipt/manual entry
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tx_file ON transactions(file_hash) WHERE file_hash IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_tx_bank ON transactions(bank_hash) WHERE bank_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);

-- Receipts waiting for the Claude API (offline, no credentials, transient errors).
CREATE TABLE IF NOT EXISTS queue (
    file_hash  TEXT PRIMARY KEY,
    path       TEXT NOT NULL,
    queued_at  TEXT NOT NULL DEFAULT (datetime('now')),
    attempts   INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def month_spend_rows(conn: sqlite3.Connection, month: str) -> list[sqlite3.Row]:
    """Counted spending for a month: bank rows already matched to a receipt are excluded."""
    return conn.execute(
        "SELECT * FROM transactions WHERE substr(date, 1, 7) = ? AND matched_to IS NULL ORDER BY date",
        (month,),
    ).fetchall()


def month_payslips(conn: sqlite3.Connection, month: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM payslips WHERE substr(pay_date, 1, 7) = ? ORDER BY pay_date", (month,)
    ).fetchall()
