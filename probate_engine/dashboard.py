"""Rich terminal dashboard — displays a live summary of engine activity."""

from datetime import datetime
from typing import Any

from rich import box
from rich.columns import Columns
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

console = Console()


def _score_color(score: str) -> str:
    return {"A": "green", "B": "yellow", "C": "red"}.get(score, "white")


def render_run_summary(
    results: list[dict],
    export_count: int,
    start_time: datetime,
    end_time: datetime,
) -> None:
    elapsed = (end_time - start_time).total_seconds()
    console.print()
    console.rule("[bold cyan]Probate Lead Engine — Run Complete[/bold cyan]")

    # ── timing ────────────────────────────────────────────────────────────────
    console.print(
        f"  Started : [dim]{start_time.strftime('%Y-%m-%d %H:%M:%S')}[/dim]  "
        f"Elapsed : [dim]{elapsed:.1f}s[/dim]"
    )
    console.print()

    # ── per-county results ────────────────────────────────────────────────────
    county_table = Table(
        "County", "Cases Found", "New Cases", "Errors",
        box=box.SIMPLE_HEAD, show_header=True, header_style="bold magenta",
    )
    total_found = total_new = 0
    for r in results:
        err_text = Text(str(r.get("errors") or "—"), style="red" if r.get("errors") else "green")
        county_table.add_row(
            r["county"],
            str(r["cases_found"]),
            str(r["new_cases"]),
            err_text,
        )
        total_found += r["cases_found"]
        total_new += r["new_cases"]
    county_table.add_section()
    county_table.add_row("[bold]TOTAL[/bold]", f"[bold]{total_found}[/bold]", f"[bold]{total_new}[/bold]", "")
    console.print(Panel(county_table, title="County Results", border_style="cyan"))


def render_stats(stats: dict) -> None:
    """Render a full stats dashboard (called after a run or on demand)."""
    console.print()
    console.rule("[bold cyan]Probate Lead Engine — Database Summary[/bold cyan]")

    # ── totals ────────────────────────────────────────────────────────────────
    panels = []

    total_panel = Panel(
        f"[bold white]{stats['total_cases']}[/bold white]\n[dim]total cases[/dim]",
        title="Cases", border_style="blue", expand=False,
    )
    unexported_panel = Panel(
        f"[bold yellow]{stats['unexported_leads']}[/bold yellow]\n[dim]pending export[/dim]",
        title="Unexported", border_style="yellow", expand=False,
    )
    panels.append(total_panel)
    panels.append(unexported_panel)
    console.print(Columns(panels))
    console.print()

    # ── by county ─────────────────────────────────────────────────────────────
    county_table = Table("County", "Cases", box=box.SIMPLE_HEAD, header_style="bold magenta")
    for county, n in sorted(stats["by_county"].items()):
        county_table.add_row(county, str(n))

    # ── by score ──────────────────────────────────────────────────────────────
    score_table = Table("Score", "Leads", box=box.SIMPLE_HEAD, header_style="bold magenta")
    for score, n in sorted(stats["by_score"].items()):
        score_table.add_row(
            Text(score, style=f"bold {_score_color(score)}"),
            str(n),
        )

    console.print(Columns([
        Panel(county_table, title="By County", border_style="cyan"),
        Panel(score_table,  title="By Lead Score", border_style="cyan"),
    ]))
    console.print()


def render_leads_table(leads: list[dict], title: str = "Leads") -> None:
    if not leads:
        console.print(f"[dim]No {title.lower()} to display.[/dim]")
        return
    table = Table(
        "Score", "County", "Filing Date", "Case #", "Decedent",
        "Personal Rep", "Property Address", "Assessed Value",
        box=box.MINIMAL_DOUBLE_HEAD, header_style="bold cyan",
        show_lines=False,
    )
    for lead in leads:
        score = lead.get("lead_score", "?")
        table.add_row(
            Text(score, style=f"bold {_score_color(score)}"),
            lead.get("county", ""),
            lead.get("filing_date", ""),
            lead.get("case_number", ""),
            lead.get("decedent_name", ""),
            lead.get("personal_rep", "") or "[dim]—[/dim]",
            lead.get("property_address", "") or "[dim]—[/dim]",
            lead.get("assessed_value", "") or "[dim]—[/dim]",
        )
    console.print(Panel(table, title=title, border_style="cyan"))


def print_info(msg: str) -> None:
    console.print(f"[cyan]ℹ[/cyan]  {msg}")


def print_success(msg: str) -> None:
    console.print(f"[green]✓[/green]  {msg}")


def print_warning(msg: str) -> None:
    console.print(f"[yellow]⚠[/yellow]  {msg}")


def print_error(msg: str) -> None:
    console.print(f"[red]✗[/red]  {msg}")
