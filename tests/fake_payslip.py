"""Generate a fake Irish ePayslip-style PDF for tests. All data is fictitious."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

DEFAULT = {
    "employer": "Fictional Widgets Ltd",
    "employee": "A. N. Other",
    "pay_date": "25/10/2026",
    "period": "Monthly  Period 10",
    "gross": "4,166.67",
    "gross_ytd": "41,666.70",
    "paye": "512.34",
    "paye_ytd": "5,123.40",
    "usc": "121.50",
    "usc_ytd": "1,215.00",
    "prsi": "175.00",
    "prsi_ytd": "1,750.00",
    "pension": "208.33",
    "pension_ytd": "2,083.30",
    "net": "3,149.50",
    "net_ytd": "31,495.00",
}


def make_payslip(path: Path, **overrides: str) -> Path:
    d = {**DEFAULT, **overrides}
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800

    def line(text: str, x: int = 50, size: int = 10) -> None:
        nonlocal y
        c.setFont("Helvetica", size)
        c.drawString(x, y, text)
        y -= 18

    def row(label: str, this: str, ytd: str) -> None:
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(50, y, label)
        c.drawRightString(330, y, this)
        c.drawRightString(450, y, ytd)
        y -= 18

    line("ePayslip", size=16)
    line(f"Employer: {d['employer']}")
    line(f"Employee: {d['employee']}      PPS No: 1234567TA")
    line(f"Pay Date: {d['pay_date']}      {d['period']}")
    line("Tax Credits: 165.00      SRCOP: 3,700.00      PRSI Class: A1")
    y -= 10
    row("Description", "This Period", "Year To Date")
    line("Payments")
    row("Basic Salary", d["gross"], d["gross_ytd"])
    row("Gross Pay", d["gross"], d["gross_ytd"])
    line("Deductions")
    row("PAYE", d["paye"], d["paye_ytd"])
    row("USC", d["usc"], d["usc_ytd"])
    row("PRSI EE", d["prsi"], d["prsi_ytd"])
    row("Pension EE", d["pension"], d["pension_ytd"])
    row("Employer PRSI", "460.42", "4,604.20")
    row("Total Deductions", "1,017.17", "10,171.70")
    y -= 10
    row("Net Pay", d["net"], d["net_ytd"])
    c.showPage()
    c.save()
    return path
