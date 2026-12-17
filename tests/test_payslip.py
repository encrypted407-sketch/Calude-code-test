from datetime import date

import pytest

from spendwise.payslip import (
    PayslipParseError,
    extract_pdf_text,
    import_payslips,
    parse_date,
    parse_payslip_pdf,
    parse_payslip_text,
)

from .fake_payslip import make_payslip


# --- PDF parsing -----------------------------------------------------------

def test_parses_fake_epayslip_pdf(tmp_path):
    pdf = make_payslip(tmp_path / "oct.pdf")
    slip = parse_payslip_pdf(pdf)
    assert slip.pay_date == date(2026, 10, 25)
    assert slip.gross == 416667
    assert slip.net == 314950
    assert slip.paye == 51234
    assert slip.usc == 12150
    assert slip.prsi == 17500
    assert slip.pension == 20833
    assert slip.employer == "Fictional Widgets Ltd"
    assert slip.warnings == []


def test_takes_this_period_not_year_to_date(tmp_path):
    slip = parse_payslip_pdf(make_payslip(tmp_path / "p.pdf"))
    assert slip.gross != 4166670  # YTD column


def test_ignores_tax_credits_srcop_prsi_class_and_employer_prsi(tmp_path):
    slip = parse_payslip_pdf(make_payslip(tmp_path / "p.pdf"))
    assert slip.paye != 16500  # tax credits
    assert slip.prsi != 46042  # employer PRSI


def test_deductions_reconcile_with_net(tmp_path):
    slip = parse_payslip_pdf(make_payslip(tmp_path / "p.pdf"))
    assert slip.gross - slip.deductions == slip.net


def test_extracted_text_contains_labels(tmp_path):
    text = extract_pdf_text(make_payslip(tmp_path / "p.pdf"))
    assert "Gross Pay" in text and "Net Pay" in text


# --- text variants -------------------------------------------------------------

def test_label_variants_with_colons_and_euro_signs():
    text = """
    ACME TEORANTA
    Payment Date: 28 Nov 2026
    Total Gross Pay: €3,000.00   €33,000.00
    Income Tax: €350.00
    Universal Social Charge: €80.25
    Employee PRSI: €120.00
    Net Pay: €2,449.75
    """
    slip = parse_payslip_text(text)
    assert slip.pay_date == date(2026, 11, 28)
    assert (slip.gross, slip.paye, slip.usc, slip.prsi, slip.pension, slip.net) == (
        300000, 35000, 8025, 12000, 0, 244975)


def test_falls_back_to_period_end_date_with_warning():
    text = "Period Ending: 31/12/2026\nGross Pay 2,000.00\nPAYE 100.00\nUSC 20.00\nPRSI 80.00\nNet Pay 1,800.00"
    slip = parse_payslip_text(text)
    assert slip.pay_date == date(2026, 12, 31)
    assert any("period end" in w for w in slip.warnings)


def test_missing_deduction_lines_are_zero_with_warning():
    slip = parse_payslip_text("Pay Date 01/12/2026\nGross Pay 1,000.00\nNet Pay 1,000.00")
    assert slip.paye == slip.usc == slip.prsi == 0
    assert len(slip.warnings) == 3


def test_net_taxable_pay_is_not_mistaken_for_net_pay():
    text = ("Pay Date: 25/10/2026\nGross Pay 3,000.00\nNet Taxable Pay 2,850.00\n"
            "PAYE 300.00\nUSC 60.00\nPRSI 120.00\nPension 150.00\nNet Pay 2,370.00")
    assert parse_payslip_text(text).net == 237000


@pytest.mark.parametrize("text", [
    "Gross Pay 1,000.00\nNet Pay 900.00",          # no date
    "Pay Date: 01/01/2026\nNet Pay 900.00",        # no gross
    "Pay Date: 01/01/2026\nGross Pay 1,000.00",    # no net
])
def test_missing_essentials_raise(text):
    with pytest.raises(PayslipParseError):
        parse_payslip_text(text)


def test_net_greater_than_gross_raises():
    with pytest.raises(PayslipParseError):
        parse_payslip_text("Pay Date: 01/01/2026\nGross Pay 100.00\nNet Pay 900.00")


@pytest.mark.parametrize("raw,expected", [
    ("25/10/2026", date(2026, 10, 25)),
    ("05-03-2026", date(2026, 3, 5)),   # day-first
    ("2026-03-05", date(2026, 3, 5)),
    ("5 Mar 2026", date(2026, 3, 5)),
    ("5 March 2026", date(2026, 3, 5)),
    ("no date here", None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


# --- inbox import ----------------------------------------------------------------

def test_import_stores_archives_and_skips_duplicates(tmp_path, conn):
    inbox, archive = tmp_path / "inbox", tmp_path / "archive"
    inbox.mkdir()
    make_payslip(inbox / "oct.pdf")
    res = import_payslips(conn, inbox, archive)
    assert [n for n, _ in res.imported] == ["oct.pdf"]
    assert not (inbox / "oct.pdf").exists()
    assert (archive / "oct.pdf").exists()
    row = conn.execute("SELECT * FROM payslips").fetchone()
    assert (row["pay_date"], row["gross"], row["net"]) == ("2026-10-25", 416667, 314950)

    # Same file dropped in again -> duplicate by file hash.
    (archive / "oct.pdf").rename(inbox / "oct-again.pdf")
    res = import_payslips(conn, inbox, archive)
    assert res.duplicates == ["oct-again.pdf"] and not res.imported
    assert (archive / "duplicates" / "oct-again.pdf").exists()

    # Different file, same payslip content (e.g. re-downloaded) -> duplicate by pay date/gross/net.
    make_payslip(inbox / "oct-redownload.pdf", employee="Someone Else")
    res = import_payslips(conn, inbox, archive)
    assert res.duplicates == ["oct-redownload.pdf"]
    assert conn.execute("SELECT count(*) FROM payslips").fetchone()[0] == 1


def test_unparseable_pdf_stays_in_inbox(tmp_path, conn):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "junk.pdf").write_bytes(b"not a pdf")
    res = import_payslips(conn, inbox, tmp_path / "archive")
    assert res.failed and res.failed[0][0] == "junk.pdf"
    assert (inbox / "junk.pdf").exists()
