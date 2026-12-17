"""spendwise command-line interface."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import click

from . import __version__
from .ai import ClaudeClient, ClaudeFailed, ClaudeUnavailable
from .bank import BankCSVError, import_bank_csv
from .config import Config, ConfigError, load_config
from .db import connect
from .files import archive_file, list_inbox
from .money import fmt, to_cents
from .payslip import import_payslips
from .receipts import add_manual, import_receipts
from .report import parse_month, previous_month, render_report, summarise_month
from .score import compute_score, render_score


class Ctx:
    def __init__(self, home: Path):
        self.home = home
        self._cfg: Config | None = None

    @property
    def cfg(self) -> Config:
        if self._cfg is None:
            try:
                self._cfg = load_config(self.home)
            except ConfigError as exc:
                raise click.ClickException(str(exc)) from exc
        return self._cfg

    def conn(self):
        return connect(self.cfg.db_path)


@click.group()
@click.version_option(__version__)
@click.option("--home", type=click.Path(file_okay=False, path_type=Path),
              default=lambda: os.environ.get("SPENDWISE_HOME", "."), show_default="SPENDWISE_HOME or .",
              help="Folder holding config.yaml, spendwise.db, inbox/ and archive/.")
@click.pass_context
def main(ctx: click.Context, home: Path) -> None:
    """spendwise - local expense tracker (EUR)."""
    ctx.obj = Ctx(home.resolve())


@main.command("import")
@click.option("--csv", "csv_files", multiple=True, type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Bank statement CSV to import (repeatable). CSVs in inbox/statements are imported too.")
@click.pass_obj
def import_cmd(obj: Ctx, csv_files: tuple[Path, ...]) -> None:
    """Process inbox/payslips, inbox/receipts and inbox/statements."""
    cfg = obj.cfg
    conn = obj.conn()
    inbox, archive = cfg.inbox_dir, cfg.archive_dir
    for sub in ("payslips", "receipts", "statements"):
        (inbox / sub).mkdir(parents=True, exist_ok=True)

    # Payslips
    pr = import_payslips(conn, inbox / "payslips", archive / "payslips")
    click.secho("Payslips", bold=True)
    for name, slip in pr.imported:
        click.echo(f"  + {name}: {slip.pay_date}  gross {fmt(slip.gross)}  net {fmt(slip.net)}")
        for w in slip.warnings:
            click.secho(f"      ! {w}", fg="yellow")
    for name in pr.duplicates:
        click.echo(f"  = {name}: already imported, moved to archive/payslips/duplicates")
    for name, err in pr.failed:
        click.secho(f"  x {name}: {err} (left in inbox)", fg="red")
    if not (pr.imported or pr.duplicates or pr.failed):
        click.echo("  nothing to import")

    # Receipts
    rr = import_receipts(conn, cfg, inbox / "receipts", archive / "receipts", ClaudeClient(cfg))
    click.secho("Receipts", bold=True)
    for name, merchant, cents, cat in rr.imported:
        click.echo(f"  + {name}: {merchant}  {fmt(cents)}  [{cat}]")
    for name in rr.duplicates:
        click.echo(f"  = {name}: already imported, moved to archive/receipts/duplicates")
    for name, err in rr.failed:
        click.secho(f"  x {name}: {err} (left in inbox)", fg="red")
    for w in rr.warnings:
        click.secho(f"  ! {w}", fg="yellow")
    if rr.queued:
        click.secho(f"  ~ {len(rr.queued)} receipt(s) queued: {rr.offline_reason}", fg="yellow")
        click.echo("    They stay in inbox/receipts and will be retried on the next `spendwise import`.")
    if not (rr.imported or rr.duplicates or rr.failed or rr.queued):
        click.echo("  nothing to import")

    # Bank statements
    statements = list_inbox(inbox / "statements", {".csv"})
    if statements or csv_files:
        click.secho("Bank statements", bold=True)
    for path in [*csv_files, *statements]:
        try:
            br = import_bank_csv(conn, cfg, path)
        except (BankCSVError, ValueError) as exc:
            click.secho(f"  x {path.name}: {exc}", fg="red")
            continue
        click.echo(f"  + {path.name}: {br.imported} new, {len(br.matched)} matched to receipts/manual entries, "
                   f"{br.already_imported} already imported, {br.skipped_credits} credits ignored"
                   + (f", {br.skipped_other} skipped" if br.skipped_other else ""))
        for desc, cents, label in br.matched:
            click.echo(f"      = {desc} {fmt(cents)} matches '{label}' (not double counted)")
        if path in statements:
            archive_file(path, archive / "statements")


@main.command()
@click.argument("amount")
@click.argument("description", nargs=-1, required=True)
@click.option("-c", "--category", help="Category name (default: guessed from description keywords).")
@click.option("-d", "--date", "on", type=click.DateTime(["%Y-%m-%d"]), help="Date (YYYY-MM-DD), default today.")
@click.pass_obj
def add(obj: Ctx, amount: str, description: tuple[str, ...], category: str | None, on) -> None:
    """Quick manual entry, e.g. `spendwise add 4.50 coffee`."""
    text = " ".join(description)
    try:
        tx_id, cat = add_manual(obj.conn(), obj.cfg, amount, text, category, on.date() if on else None)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Added #{tx_id}: {fmt(to_cents(amount))} {text} [{cat}] "
               f"on {(on.date() if on else date.today()).isoformat()}")


@main.command()
@click.argument("month", required=False)
@click.pass_obj
def report(obj: Ctx, month: str | None) -> None:
    """Income vs spend by category for MONTH (YYYY-MM, default this month)."""
    try:
        month = parse_month(month)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="MONTH") from exc
    click.echo(render_report(summarise_month(obj.conn(), obj.cfg, month), obj.cfg))


@main.command()
@click.argument("month", required=False)
@click.option("--no-ai", is_flag=True, help="Skip the Claude-written summary.")
@click.pass_obj
def score(obj: Ctx, month: str | None, no_ai: bool) -> None:
    """Money-mindfulness score /10 for MONTH (YYYY-MM, default this month)."""
    try:
        month = parse_month(month)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="MONTH") from exc
    conn, cfg = obj.conn(), obj.cfg
    summary = summarise_month(conn, cfg, month)
    prev = summarise_month(conn, cfg, previous_month(month))
    result = compute_score(summary, prev if prev.has_data else None, cfg)
    click.echo(render_score(result))
    if not summary.has_data:
        click.echo("\nNo payslips or spending recorded for this month yet.")
        return
    if no_ai:
        return
    click.echo("")
    try:
        ai = ClaudeClient(cfg).summarise_score(result.to_dict(summary))
    except (ClaudeUnavailable, ClaudeFailed) as exc:
        click.secho(f"(Summary unavailable: {exc})", fg="yellow")
        return
    click.secho("Summary", bold=True)
    click.echo(click.wrap_text(ai.summary, width=78, initial_indent="  ", subsequent_indent="  "))
    click.secho("Suggestions", bold=True)
    for tip in ai.suggestions[:3]:
        click.echo(click.wrap_text(tip, width=78, initial_indent="  - ", subsequent_indent="    "))


if __name__ == "__main__":
    main()
