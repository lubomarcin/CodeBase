"""Rich-based CLI output for the staffing allocation plan.

Entry point: print_allocation(grid, project, report, console=None)
"""
from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from src.models.allocation import AllocationGrid
from src.models.project import ProjectInput
from src.engine.validator import ValidationReport

# Phase colour palette (cycles if there are more than 6 phases)
_PHASE_COLOURS = ["cyan", "magenta", "blue", "green", "yellow", "red"]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def print_allocation(
    grid: AllocationGrid,
    project: ProjectInput,
    report: ValidationReport,
    console: Console | None = None,
) -> None:
    """Print the complete staffing plan to the terminal.

    Sections printed in order:
    1. Allocation grid             (roles × months, colour-coded FTE)
    2. Role summary                (allocated vs estimated PD, delta%)
    3. Month summary               (total FTE and PD per month)
    4. Capacity adjustment table   (only when recommendations exist)
    5. Warnings                    (if any)
    """
    if console is None:
        console = Console()

    console.print()
    console.print(
        Rule(f"[bold]Staffing Plan  {project.timeline.start}[/bold]"),
        style="white",
    )
    console.print()

    _print_grid(console, grid, project)
    console.print()
    _print_role_summary(console, report, project)
    console.print()
    _print_month_summary(console, report, project)
    console.print()
    if report.capacity_adjustments:
        _print_capacity_adjustments(console, report)
        console.print()
    _print_warnings(console, report)


# ---------------------------------------------------------------------------
# Section: allocation grid
# ---------------------------------------------------------------------------

def _print_grid(
    console: Console,
    grid: AllocationGrid,
    project: ProjectInput,
) -> None:
    month_phase, phase_colour = _build_month_maps(project)
    months = project.timeline.all_months
    phase_first = {p.months()[0]: p.name for p in project.timeline.phases}

    table = Table(
        title="[bold]Allocation Grid[/bold]  (FTE per person per month)",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_header=True,
        show_edge=False,
        pad_edge=False,
        header_style="bold",
    )

    table.add_column("Role", style="bold white", no_wrap=True, min_width=22)

    for month in months:
        table.add_column(month, justify="center", min_width=7)

    # Phase banner row — abbreviated phase name in first month cell, blank for rest
    banner: list[str] = []
    for month in months:
        phase_name = month_phase.get(month, "")
        colour = phase_colour.get(phase_name, "white")
        if month in phase_first:
            label = phase_name[:7]  # hard-truncate to column width — no Unicode ellipsis
            banner.append(f"[{colour}]{label}[/{colour}]")
        else:
            banner.append("")
    table.add_row("[dim]Phase[/dim]", *banner, style="dim")

    for role_name in grid.roles():
        cells: list[str] = [_fte_cell(grid.get(role_name, m)) for m in months]
        table.add_row(role_name, *cells)

    console.print(table)


def _fte_cell(fte: float) -> str:
    """Return a Rich markup string for a single FTE value."""
    if fte >= 1.0 - 1e-6:
        return "[bold green]1.00[/bold green]"
    if fte >= 0.5:
        return f"[yellow]{fte:.2f}[/yellow]"
    if fte >= 0.1:
        return f"[dark_orange]{fte:.2f}[/dark_orange]"
    if fte > 0:
        return f"[dim red]{fte:.2f}[/dim red]"
    return "[dim].[/dim]"


# ---------------------------------------------------------------------------
# Section: role summary
# ---------------------------------------------------------------------------

def _print_role_summary(
    console: Console,
    report: ValidationReport,
    project: ProjectInput,
) -> None:
    table = Table(
        title="[bold]Role Summary[/bold]  (person-days)",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_edge=False,
        pad_edge=False,
    )
    table.add_column("Role", style="bold white", no_wrap=True, min_width=22)
    table.add_column("Allocated PD", justify="right", min_width=12)
    table.add_column("Estimated PD", justify="right", min_width=12)
    table.add_column("Delta %", justify="right", min_width=9)
    table.add_column("Status", justify="center", min_width=8)

    cfg = project.config

    for role_name, s in report.per_role_summary.items():
        delta_style, status = _delta_display(s.delta_pct, cfg.effort_tolerance_pct)
        table.add_row(
            role_name,
            f"{s.allocated_pd:.1f}",
            f"{s.estimated_pd:.1f}",
            f"[{delta_style}]{s.delta_pct:+.1f}%[/{delta_style}]",
            status,
        )

    console.print(table)


# ---------------------------------------------------------------------------
# Section: month summary
# ---------------------------------------------------------------------------

def _print_month_summary(
    console: Console,
    report: ValidationReport,
    project: ProjectInput,
) -> None:
    month_phase, phase_colour = _build_month_maps(project)

    table = Table(
        title="[bold]Month Summary[/bold]",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_edge=False,
        pad_edge=False,
    )
    table.add_column("Month", style="bold", min_width=9)
    table.add_column("Phase", min_width=14)
    table.add_column("Total FTE", justify="right", min_width=10)
    table.add_column("Total PD", justify="right", min_width=10)

    for month in project.timeline.all_months:
        ms = report.per_month_summary.get(month)
        if ms is None:
            continue
        phase_name = month_phase.get(month, "—")
        colour = phase_colour.get(phase_name, "white")
        table.add_row(
            month,
            f"[{colour}]{phase_name}[/{colour}]",
            f"{ms.total_fte:.2f}",
            f"{ms.total_pd:.1f}",
        )

    console.print(table)
    console.print()

    # Phase-level pass/fail bar
    _print_phase_summary(console, report, project)


def _print_phase_summary(
    console: Console,
    report: ValidationReport,
    project: ProjectInput,
) -> None:
    _, phase_colour = _build_month_maps(project)

    table = Table(
        title="[bold]Phase Summary[/bold]  (all teams combined)",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_edge=False,
        pad_edge=False,
    )
    table.add_column("Phase", style="bold", min_width=14)
    table.add_column("Allocated PD", justify="right", min_width=12)
    table.add_column("Estimated PD", justify="right", min_width=12)
    table.add_column("Delta %", justify="right", min_width=9)
    table.add_column("Tolerance", justify="center", min_width=10)

    cfg = project.config

    for phase in project.timeline.phases:
        ps = report.per_phase_summary.get(phase.name)
        if ps is None:
            table.add_row(phase.name, "-", "-", "-", "[dim]no estimate[/dim]")
            continue
        colour = phase_colour.get(phase.name, "white")
        delta_style, _ = _delta_display(ps.delta_pct, cfg.effort_tolerance_pct)
        tolerance_cell = "[green]PASS[/green]" if ps.within_tolerance else "[red]FAIL[/red]"
        table.add_row(
            f"[{colour}]{phase.name}[/{colour}]",
            f"{ps.allocated_pd:.1f}",
            f"{ps.estimated_pd:.1f}",
            f"[{delta_style}]{ps.delta_pct:+.1f}%[/{delta_style}]",
            tolerance_cell,
        )

    console.print(table)


# ---------------------------------------------------------------------------
# Section: capacity adjustment recommendations
# ---------------------------------------------------------------------------

def _print_capacity_adjustments(
    console: Console,
    report: ValidationReport,
) -> None:
    """Print the Capacity Adjustment Recommendations table."""
    table = Table(
        title="[bold]Capacity Adjustment Recommendations[/bold]",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_edge=False,
        pad_edge=False,
    )
    table.add_column("Team", style="bold white", no_wrap=True, min_width=12)
    table.add_column("Phase", no_wrap=True, min_width=14)
    table.add_column("Est. PD", justify="right", min_width=9)
    table.add_column("Orig Cap PD", justify="right", min_width=11)
    table.add_column("Orig Delta", justify="right", min_width=10)
    table.add_column("Rec Cap PD", justify="right", min_width=10)
    table.add_column("Rec Delta", justify="right", min_width=9)
    table.add_column("In Bounds", justify="center", min_width=9)
    table.add_column("Adjustments", min_width=30)

    for s in report.capacity_adjustments:
        orig_style, _ = _delta_display(s.original_delta_pct, tolerance=10.0)
        rec_style = "green" if s.within_tolerance or s.adjustment_achievable else "yellow"

        if s.within_tolerance:
            bounds_cell = "[green]YES[/green]"
        elif s.adjustment_achievable:
            bounds_cell = "[yellow]ADJ[/yellow]"
        else:
            bounds_cell = "[red]BEST[/red]"

        adj_parts: list[str] = []
        for adj in s.adjustments:
            parts: list[str] = []
            if adj.recommended_count != adj.original_count:
                delta = adj.recommended_count - adj.original_count
                sign = "+" if delta > 0 else ""
                parts.append(f"{adj.role_name}: count {sign}{delta}")
            if abs(adj.recommended_max_fte - adj.original_max_fte) > 1e-4:
                delta_fte = adj.recommended_max_fte - adj.original_max_fte
                sign = "+" if delta_fte > 0 else ""
                parts.append(f"{adj.role_name}: fte {sign}{delta_fte:.2f}")
            adj_parts.extend(parts)
        adj_text = "; ".join(adj_parts) if adj_parts else "[dim]none[/dim]"

        table.add_row(
            s.team_name,
            s.phase_name,
            f"{s.estimated_pd:.1f}",
            f"{s.original_capacity_pd:.1f}",
            f"[{orig_style}]{s.original_delta_pct:+.1f}%[/{orig_style}]",
            f"{s.recommended_capacity_pd:.1f}",
            f"[{rec_style}]{s.recommended_delta_pct:+.1f}%[/{rec_style}]",
            bounds_cell,
            adj_text,
        )

    console.print(table)
    console.print(
        "[dim]  In Bounds: YES=already OK  ADJ=recommendation achieves bounds  "
        "BEST=best-effort (bounds not fully achievable)[/dim]"
    )


# ---------------------------------------------------------------------------
# Section: warnings
# ---------------------------------------------------------------------------

def _print_warnings(console: Console, report: ValidationReport) -> None:
    if not report.warnings:
        console.print("[bold green]No warnings -- all constraints satisfied.[/bold green]")
        return

    lines = Text()
    for warning in report.warnings:
        if "under" in warning.lower() or "idle" in warning.lower() or "exceeds" in warning.lower():
            style = "red"
        else:
            style = "yellow"
        lines.append(f"  * {warning}\n", style=style)

    console.print(
        Panel(
            lines,
            title=f"[bold yellow]WARNINGS ({len(report.warnings)})[/bold yellow]",
            border_style="yellow",
            expand=False,
        )
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_month_maps(
    project: ProjectInput,
) -> tuple[dict[str, str], dict[str, str]]:
    """Return (month→phase_name, phase_name→colour) dicts."""
    month_phase: dict[str, str] = {}
    phase_colour: dict[str, str] = {}
    for i, phase in enumerate(project.timeline.phases):
        colour = _PHASE_COLOURS[i % len(_PHASE_COLOURS)]
        phase_colour[phase.name] = colour
        for m in phase.months():
            month_phase[m] = phase.name
    return month_phase, phase_colour


def _delta_display(delta_pct: float, tolerance: float) -> tuple[str, str]:
    """Return (rich_style, status_cell) for a delta percentage."""
    if abs(delta_pct) <= tolerance:
        return "green", "[green]OK[/green]"
    if delta_pct > 0:
        return "yellow", "[yellow]OVER[/yellow]"
    return "red", "[red]UNDER[/red]"
