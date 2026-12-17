"""Monthly figures: income vs spend, by category, needs vs wants."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from .config import Config
from .db import month_payslips, month_spend_rows
from .money import fmt

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def parse_month(value: str | None) -> str:
    """Accept 'YYYY-MM' (or None for the current month)."""
    if value is None:
        return date.today().strftime("%Y-%m")
    if not MONTH_RE.match(value):
        raise ValueError(f"month must look like 2026-11, got '{value}'")
    return value


def previous_month(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


@dataclass
class CategoryLine:
    category: str
    kind: str
    spent: int
    budget: int | None
    count: int


@dataclass
class MonthSummary:
    month: str
    payslip_count: int = 0
    gross: int = 0
    net: int = 0
    paye: int = 0
    usc: int = 0
    prsi: int = 0
    pension: int = 0
    spend: int = 0
    tx_count: int = 0
    needs: int = 0
    wants: int = 0
    unclassified: int = 0
    categories: list[CategoryLine] = field(default_factory=list)

    @property
    def savings(self) -> int:
        return self.net - self.spend

    @property
    def savings_rate(self) -> float | None:
        return self.savings / self.net if self.net > 0 else None

    @property
    def has_data(self) -> bool:
        return self.payslip_count > 0 or self.tx_count > 0


def summarise_month(conn: sqlite3.Connection, cfg: Config, month: str) -> MonthSummary:
    s = MonthSummary(month=month)
    for p in month_payslips(conn, month):
        s.payslip_count += 1
        for f in ("gross", "net", "paye", "usc", "prsi", "pension"):
            setattr(s, f, getattr(s, f) + p[f])
    totals: dict[str, list[int]] = {}
    for t in month_spend_rows(conn, month):
        s.tx_count += 1
        s.spend += t["amount"]
        totals.setdefault(t["category"], [0, 0])
        totals[t["category"]][0] += t["amount"]
        totals[t["category"]][1] += 1
    cats = list(cfg.categories) + [c for c in totals if c not in cfg.categories]
    for cat in cats:
        spent, count = totals.get(cat, [0, 0])
        if spent == 0 and cat not in cfg.budgets:
            continue
        kind = cfg.kind_of(cat)
        s.categories.append(CategoryLine(cat, kind, spent, cfg.budgets.get(cat), count))
        if kind == "need":
            s.needs += spent
        elif kind == "want":
            s.wants += spent
        else:
            s.unclassified += spent
    return s


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def render_report(s: MonthSummary, cfg: Config) -> str:
    c = cfg.currency
    out = [f"spendwise report - {s.month}", "=" * 40, ""]
    out.append(f"INCOME ({s.payslip_count} payslip{'s' if s.payslip_count != 1 else ''})")
    out.append(f"  Gross pay        {fmt(s.gross, c):>12}")
    out.append(f"  PAYE             {fmt(-s.paye, c):>12}")
    out.append(f"  USC              {fmt(-s.usc, c):>12}")
    out.append(f"  PRSI             {fmt(-s.prsi, c):>12}")
    out.append(f"  Pension          {fmt(-s.pension, c):>12}")
    out.append(f"  Net pay          {fmt(s.net, c):>12}")
    out.append("")
    out.append(f"SPENDING ({s.tx_count} transactions)")
    out.append(f"  {'Category':<16}{'Type':<8}{'Spent':>11}{'Budget':>11}{'Used':>7}")
    for line in s.categories:
        used = _pct(line.spent, line.budget) if line.budget else ""
        flag = "  over" if line.budget and line.spent > line.budget else ""
        out.append(f"  {line.category:<16}{line.kind[:6]:<8}{fmt(line.spent, c):>11}"
                   f"{fmt(line.budget, c) if line.budget else '':>11}{used:>7}{flag}")
    out.append(f"  {'TOTAL':<24}{fmt(s.spend, c):>11}{fmt(sum(cfg.budgets.values()), c):>11}")
    out.append("")
    out.append("NEEDS vs WANTS")
    out.append(f"  Needs            {fmt(s.needs, c):>12}  {_pct(s.needs, s.spend):>5} of spend")
    out.append(f"  Wants            {fmt(s.wants, c):>12}  {_pct(s.wants, s.spend):>5} of spend")
    if s.unclassified:
        out.append(f"  Unclassified     {fmt(s.unclassified, c):>12}  {_pct(s.unclassified, s.spend):>5} of spend")
    out.append("")
    out.append("BALANCE")
    out.append(f"  Net income       {fmt(s.net, c):>12}")
    out.append(f"  Spending         {fmt(-s.spend, c):>12}")
    out.append(f"  Saved            {fmt(s.savings, c):>12}"
               + (f"  ({100 * s.savings_rate:.1f}% of net)" if s.savings_rate is not None else ""))
    if cfg.savings_monthly_amount:
        out.append(f"  Savings goal     {fmt(cfg.savings_monthly_amount, c):>12}  "
                   f"{'met' if s.savings >= cfg.savings_monthly_amount else 'not met'}")
    if not s.has_data:
        out.append("")
        out.append("No payslips or spending recorded for this month yet.")
    return "\n".join(out)
