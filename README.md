# spendwise

A local, privacy-first expense tracker CLI for Ireland (EUR). Your data stays in a
SQLite file on your machine. The only thing sent over the network is a receipt
image/PDF, or a month's score figures, sent to the Claude API when you ask for them.

- **Income**: parses Irish payslip PDFs (ePayslip-style) for pay date, gross, net, PAYE, USC, PRSI and pension
- **Spending**: reads receipt photos/PDFs with Claude vision (merchant, date, total, items, category),
  imports bank statement CSVs, and takes quick manual entries
- **Reports**: income vs spend, by category, against budgets, needs vs wants
- **Score**: a transparent rules-based money-mindfulness score out of 10, plus a short
  Claude-written summary with 2-3 suggestions

## Install

Requires Python 3.10+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp config.example.yaml config.yaml    # then edit categories, budgets, savings goal
```

Receipt reading and the score summary use the Claude API. Sign in once:

```bash
ant auth login        # or: export ANTHROPIC_API_KEY=sk-ant-...
```

Everything else works offline.

## Folder layout

spendwise looks in the current folder (or `--home DIR`, or `$SPENDWISE_HOME`):

```
config.yaml
spendwise.db              # created on first run
inbox/
  payslips/               # drop payslip PDFs here
  receipts/               # receipt photos (.jpg .jpeg .png .gif .webp) or PDFs
  statements/             # bank statement CSVs (optional; see --csv too)
archive/                  # processed files are moved here
  payslips/  receipts/  statements/
  */duplicates/           # files that were already imported
```

## Commands

```bash
spendwise import                     # process all inboxes
spendwise import --csv ~/Downloads/aib-nov.csv
spendwise add 4.50 coffee            # quick manual entry (category guessed from keywords)
spendwise add 62.10 weekly shop -c groceries -d 2026-11-05
spendwise report                     # this month
spendwise report 2026-11
spendwise score 2026-11              # score + Claude summary
spendwise score 2026-11 --no-ai      # score only, fully offline
```

### `import`

**Payslips.** Each PDF in `inbox/payslips` is read with pdfplumber. The parser takes
the *This Period* amount (the first amount on the line, not *Year To Date*) for Gross
Pay, Net Pay, PAYE, USC, PRSI (employee) and Pension (employee). It skips lines such
as Tax Credits, SRCOP, PRSI Class and Employer PRSI/pension. Imported files move to
`archive/payslips`. A payslip counts as a duplicate if it is the same file (SHA-256)
or has the same pay date, gross and net. Duplicates move to
`archive/payslips/duplicates`. Files it can't parse, such as scanned PDFs with no
text layer, stay in the inbox with an error.

**Receipts.** Each file is sent to Claude, which returns structured data: merchant,
date, total, currency, line items and one of your configured categories. If the API
can't be reached (no network, no credentials, rate limit, server error), the receipt
is **queued**. It stays in the inbox and is tracked in the `queue` table, and the next
`import` retries it. After the first failure, the rest of that run is queued without
calling the API again.

**Bank CSVs.** Columns are auto-detected for common Irish exports (AIB, BOI, PTSB,
Revolut, N26). You can override them under `bank_csv` in the config. Only money going
out is imported. Credits are ignored because income comes from payslips, which
avoids counting your salary twice. Revolut rows that are pending, reverted or
declined are skipped, and so are rows matching `ignore_keywords` (e.g. transfers to
savings). Categories come from the `keywords` lists.

**De-duplication**
- Re-importing the same or an overlapping statement doesn't create duplicates. Each
  row has a hash of date, amount and description. Identical rows within one file,
  such as two €4.50 coffees on the same day, are kept apart.
- A bank row with the **same amount within ±3 days** (`match_window_days`) of a
  receipt or manual entry is stored but linked to that entry (`matched_to`), so it
  is never counted twice. The receipt's category and details win. This works in
  either order: when a receipt arrives after the statement, the existing bank row
  gets linked.

### `report [YYYY-MM]`

Income (gross, deductions, net), spending by category against budget, needs vs wants,
and what you saved compared with your savings goal.

### `score [YYYY-MM]`

Four rules-based parts. The default weights (configurable, total 10) are:

| Part | Points | Rule |
|---|---|---|
| Savings rate | 3 | (net − spend) / net. Full points at `savings_goal.target_rate_pct`, scaling linearly to 0 at 0% |
| Needs vs wants | 2.5 | Wants as % of net pay. Full points at or under `wants_target_pct` (30%), 0 at double that |
| Budget adherence | 2.5 | Average over budgeted categories of min(1, budget / spent) |
| Month-on-month trend | 2 | Full points if spending is flat or down vs last month, 0 at +20% |

When a part can't be measured (no previous month, no budgets, no spending), it gets
neutral half points and says why. Each part prints its points and the numbers behind
them. Claude only sees that breakdown, as JSON. It writes the summary and the
suggestions but never changes the score.

## Configuration

See [`config.example.yaml`](config.example.yaml). Main sections:

- `categories`: the category list (`other` is the fallback)
- `budgets`: monthly EUR budget per category
- `needs_wants`: which categories are needs and which are wants
- `savings_goal`: `target_rate_pct` (used by the score) and an optional `monthly_amount`
- `keywords`: merchant/description keywords per category (whole-word, case-insensitive)
- `score`: `wants_target_pct` and part weights
- `bank_csv`: match window, column overrides, `date_format`, `amount_sign`, `ignore_keywords`
- `claude`: model (default `claude-opus-5-5`) and effort

## Privacy notes

- `spendwise.db`, `inbox/` and `archive/` are in `.gitignore`. Don't commit them.
- Receipt images are sent to the Claude API. Payslips and bank CSVs never leave your machine.
- The score summary sends only that month's totals and category figures.

## Tests

```bash
pytest
```

The payslip tests generate a **fake** ePayslip PDF with reportlab
(`tests/fake_payslip.py`; all data is fictitious). They check field extraction,
This Period vs YTD, the skipped reference lines, alternative labels and date
formats, error cases, archiving, and duplicate detection. Other tests cover bank-CSV
de-duplication, receipt queueing (using a fake Claude client) and the score rules.

## Limitations

- Payslip layouts vary by payroll provider. The parser is label-based and tolerant,
  but if yours isn't recognised, run `python -c "from spendwise.payslip import extract_pdf_text; print(extract_pdf_text('file.pdf'))"`
  and adjust the patterns in `spendwise/payslip.py`.
- Foreign-currency receipts are stored as-is, without conversion, and a warning is shown.
- HEIC photos aren't supported. Export them as JPEG first.
