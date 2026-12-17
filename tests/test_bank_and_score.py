"""Lighter coverage of bank de-duplication, receipt queueing and the score rules."""

from datetime import date

from spendwise.ai import ClaudeUnavailable, ReceiptData
from spendwise.bank import import_bank_csv
from spendwise.receipts import add_manual, import_receipts
from spendwise.report import summarise_month
from spendwise.score import compute_score


def test_bank_csv_dedupes_against_manual_entry_and_reimport(tmp_path, cfg, conn):
    add_manual(conn, cfg, "4.50", "coffee", on=date(2026, 11, 3))
    csv = tmp_path / "aib.csv"
    csv.write_text(
        "Posted Transactions Date,Description1,Debit Amount,Credit Amount\n"
        "04/11/2026,BUTLERS CHOC CAFE,4.50,\n"
        "05/11/2026,TESCO STORES 3021,62.10,\n"
        "05/11/2026,SALARY,,3149.50\n"
    )
    res = import_bank_csv(conn, cfg, csv)
    assert res.imported == 1 and len(res.matched) == 1 and res.skipped_credits == 1
    s = summarise_month(conn, cfg, "2026-11")
    assert s.spend == 450 + 6210  # coffee counted once
    assert {c.category for c in s.categories if c.spent} == {"coffee", "groceries"}

    again = import_bank_csv(conn, cfg, csv)
    assert again.already_imported == 2 and again.imported == 0


class FakeClaude:
    def __init__(self, fail=False):
        self.fail = fail

    def extract_receipt(self, path):
        if self.fail:
            raise ClaudeUnavailable("offline")
        return ReceiptData(is_receipt=True, merchant="Lidl", date="2026-11-04", total=23.40,
                           currency="EUR", category="Groceries", items=[])


def test_receipts_queue_when_offline_then_import(tmp_path, cfg, conn):
    inbox = tmp_path / "in"
    inbox.mkdir()
    (inbox / "r1.jpg").write_bytes(b"fake image 1")
    res = import_receipts(conn, cfg, inbox, tmp_path / "arch", FakeClaude(fail=True))
    assert res.queued == ["r1.jpg"] and (inbox / "r1.jpg").exists()
    assert conn.execute("SELECT count(*) FROM queue").fetchone()[0] == 1

    res = import_receipts(conn, cfg, inbox, tmp_path / "arch", FakeClaude())
    assert res.imported[0][1:] == ("Lidl", 2340, "groceries")
    assert conn.execute("SELECT count(*) FROM queue").fetchone()[0] == 0
    assert not (inbox / "r1.jpg").exists()


def test_score_parts_and_total(cfg, conn):
    conn.execute("INSERT INTO payslips (pay_date, gross, net) VALUES ('2026-11-25', 400000, 300000)")
    add_manual(conn, cfg, "1600", "rent", on=date(2026, 11, 1))
    add_manual(conn, cfg, "300", "dinner", category="eating_out", on=date(2026, 11, 10))  # budget 200
    add_manual(conn, cfg, "2000", "rent", on=date(2026, 10, 1))
    s = summarise_month(conn, cfg, "2026-11")
    prev = summarise_month(conn, cfg, "2026-10")
    score = compute_score(s, prev, cfg)
    parts = {p.name: p.points for p in score.parts}
    # saved 1100 of 3000 = 36.7% >= 20% target
    assert parts["Savings rate"] == 3.0
    # wants 300 / 3000 = 10% <= 30%
    assert parts["Needs vs wants"] == 2.5
    # rent on budget (1.0), eating_out 200/300 (0.667), others 0 spent (1.0): 7 budgets... mean * 2.5
    assert 2.0 < parts["Budget adherence"] < 2.5
    # spend 1900 vs 2000 -> down -> full
    assert parts["Month-on-month trend"] == 2.0
    assert score.total == round(sum(parts.values()), 1)
