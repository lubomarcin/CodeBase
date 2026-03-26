"""Excel export for the staffing allocation grid.

export_to_excel(grid, project, report, path) writes a .xlsx file with:
  - Sheet "Allocation Grid": phase-labeled column headers, FTE values,
    colour-coded cells (green→yellow→orange→white).
  - Sheet "Summary": per-role, per-phase, and per-month summary tables.
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import (
    Alignment,
    Border,
    Font,
    PatternFill,
    Side,
)
from openpyxl.utils import get_column_letter

from src.models.allocation import AllocationGrid
from src.models.project import ProjectInput
from src.engine.validator import ValidationReport

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------

_FILL_FULL   = PatternFill("solid", fgColor="00B050")   # green  — 1.0 FTE
_FILL_HIGH   = PatternFill("solid", fgColor="92D050")   # light-green — 0.75–0.99
_FILL_MID    = PatternFill("solid", fgColor="FFFF00")   # yellow  — 0.5–0.74
_FILL_LOW    = PatternFill("solid", fgColor="FFC000")   # amber   — 0.25–0.49
_FILL_TRACE  = PatternFill("solid", fgColor="FF9900")   # orange  — 0.01–0.24
_FILL_EMPTY  = PatternFill("solid", fgColor="F2F2F2")   # light grey — 0.0
_FILL_HEADER = PatternFill("solid", fgColor="4472C4")   # blue    — column headers
_FILL_PHASE  = PatternFill("solid", fgColor="8EA9DB")   # pale-blue — phase banner

_FONT_WHITE_BOLD = Font(bold=True, color="FFFFFF")
_FONT_BOLD       = Font(bold=True)

_THIN_SIDE  = Side(style="thin")
_THIN_BORDER = Border(
    left=_THIN_SIDE, right=_THIN_SIDE,
    top=_THIN_SIDE, bottom=_THIN_SIDE,
)

_CENTER = Alignment(horizontal="center", vertical="center")
_LEFT   = Alignment(horizontal="left",   vertical="center")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def export_to_excel(
    grid: AllocationGrid,
    project: ProjectInput,
    report: ValidationReport,
    path: str | Path,
) -> None:
    """Write the allocation grid and summary to *path* (.xlsx).

    Args:
        grid:    Completed allocation grid from allocate().
        project: Validated project definition.
        report:  ValidationReport from validate().
        path:    Destination file path (will be created/overwritten).
    """
    wb = Workbook()
    _write_grid_sheet(wb, grid, project)
    _write_summary_sheet(wb, project, report)
    if report.capacity_adjustments:
        _write_capacity_adjustments_sheet(wb, report)
    wb.save(path)


# ---------------------------------------------------------------------------
# Sheet 1 — Allocation Grid
# ---------------------------------------------------------------------------

def _write_grid_sheet(
    wb: Workbook,
    grid: AllocationGrid,
    project: ProjectInput,
) -> None:
    ws = wb.active
    ws.title = "Allocation Grid"

    all_months = project.timeline.all_months

    # Build a mapping: month → phase_name for banner row
    month_to_phase: dict[str, str] = {}
    for phase in project.timeline.phases:
        for m in phase.months():
            month_to_phase[m] = phase.name

    # ---- Row 1: Role header + phase banner ----
    ws.cell(row=1, column=1, value="Role").font = _FONT_WHITE_BOLD
    ws.cell(row=1, column=1).fill = _FILL_HEADER
    ws.cell(row=1, column=1).alignment = _CENTER
    ws.cell(row=1, column=1).border = _THIN_BORDER

    col_offset = 2  # data columns start at column 2
    for col_idx, month in enumerate(all_months, start=col_offset):
        phase_name = month_to_phase.get(month, "")
        ws.cell(row=1, column=col_idx, value=phase_name)

    # Merge phase banner cells
    _merge_phase_banners(ws, all_months, month_to_phase, row=1, col_offset=col_offset)

    # Style all phase banner cells (including merged ones)
    for col_idx in range(col_offset, col_offset + len(all_months)):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _FILL_PHASE
        cell.font = _FONT_BOLD
        cell.alignment = _CENTER
        cell.border = _THIN_BORDER

    # ---- Row 2: "Role" label + month labels ----
    ws.cell(row=2, column=1, value="Role").font = _FONT_WHITE_BOLD
    ws.cell(row=2, column=1).fill = _FILL_HEADER
    ws.cell(row=2, column=1).alignment = _CENTER
    ws.cell(row=2, column=1).border = _THIN_BORDER

    for col_idx, month in enumerate(all_months, start=col_offset):
        cell = ws.cell(row=2, column=col_idx, value=month)
        cell.fill = _FILL_HEADER
        cell.font = _FONT_WHITE_BOLD
        cell.alignment = _CENTER
        cell.border = _THIN_BORDER

    # ---- Rows 3+: role name + FTE values ----
    # Respect project-defined role order
    ordered_names = [
        name
        for team in project.teams
        for role in team.roles
        for name in _person_names_for(role)
    ]

    for row_idx, name in enumerate(ordered_names, start=3):
        # Role name cell
        cell = ws.cell(row=row_idx, column=1, value=name)
        cell.font = _FONT_BOLD
        cell.alignment = _LEFT
        cell.border = _THIN_BORDER

        for col_idx, month in enumerate(all_months, start=col_offset):
            fte = grid.get(name, month)
            value_cell = ws.cell(row=row_idx, column=col_idx)
            if fte > 0:
                value_cell.value = round(fte, 1)
            # leave 0-FTE cells empty (cleaner look)
            value_cell.fill = _fte_fill(fte)
            value_cell.alignment = _CENTER
            value_cell.border = _THIN_BORDER

    # ---- Column widths ----
    ws.column_dimensions["A"].width = 24  # role names
    for col_idx in range(col_offset, col_offset + len(all_months)):
        ws.column_dimensions[get_column_letter(col_idx)].width = 9

    # Freeze panes at C3 so headers and role names stay visible when scrolling
    ws.freeze_panes = "B3"


def _merge_phase_banners(
    ws,
    all_months: list[str],
    month_to_phase: dict[str, str],
    row: int,
    col_offset: int,
) -> None:
    """Merge consecutive cells in *row* that share the same phase name."""
    if not all_months:
        return

    start_col = col_offset
    current_phase = month_to_phase.get(all_months[0], "")

    for i, month in enumerate(all_months[1:], start=1):
        phase = month_to_phase.get(month, "")
        if phase != current_phase:
            end_col = col_offset + i - 1
            if end_col > start_col:
                ws.merge_cells(
                    start_row=row, start_column=start_col,
                    end_row=row, end_column=end_col,
                )
            start_col = col_offset + i
            current_phase = phase

    # Close the last group
    end_col = col_offset + len(all_months) - 1
    if end_col > start_col:
        ws.merge_cells(
            start_row=row, start_column=start_col,
            end_row=row, end_column=end_col,
        )


def _fte_fill(fte: float) -> PatternFill:
    if fte >= 1.0 - 1e-6:
        return _FILL_FULL
    if fte >= 0.75:
        return _FILL_HIGH
    if fte >= 0.50:
        return _FILL_MID
    if fte >= 0.25:
        return _FILL_LOW
    if fte > 1e-6:
        return _FILL_TRACE
    return _FILL_EMPTY


# ---------------------------------------------------------------------------
# Sheet 2 — Summary
# ---------------------------------------------------------------------------

def _write_summary_sheet(
    wb: Workbook,
    project: ProjectInput,
    report: ValidationReport,
) -> None:
    ws = wb.create_sheet("Summary")
    row = 1

    row = _write_section_header(ws, row, "Role Summary")
    row = _write_role_summary(ws, row, report)
    row += 1

    row = _write_section_header(ws, row, "Phase Summary")
    row = _write_phase_summary(ws, row, report, project.config.effort_tolerance_pct)
    row += 1

    row = _write_section_header(ws, row, "Month Summary")
    row = _write_month_summary(ws, row, report)

    # Column widths
    ws.column_dimensions["A"].width = 28
    for col_letter in ("B", "C", "D", "E"):
        ws.column_dimensions[col_letter].width = 16


def _write_section_header(ws, row: int, title: str) -> int:
    cell = ws.cell(row=row, column=1, value=title)
    cell.font = Font(bold=True, size=12, color="FFFFFF")
    cell.fill = _FILL_HEADER
    cell.alignment = _CENTER
    # Merge across 5 columns
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
    for col in range(1, 6):
        ws.cell(row=row, column=col).fill = _FILL_HEADER
        ws.cell(row=row, column=col).border = _THIN_BORDER
    return row + 1


def _header_row(ws, row: int, labels: list[str]) -> int:
    for col, label in enumerate(labels, start=1):
        cell = ws.cell(row=row, column=col, value=label)
        cell.font = _FONT_WHITE_BOLD
        cell.fill = _FILL_PHASE
        cell.alignment = _CENTER
        cell.border = _THIN_BORDER
    return row + 1


def _write_role_summary(ws, row: int, report: ValidationReport) -> int:
    row = _header_row(ws, row, ["Role", "Allocated PD", "Estimated PD", "Delta %", ""])
    for name, summary in report.per_role_summary.items():
        ws.cell(row=row, column=1, value=name).border = _THIN_BORDER
        ws.cell(row=row, column=2, value=round(summary.allocated_pd, 1)).border = _THIN_BORDER
        ws.cell(row=row, column=3, value=round(summary.estimated_pd, 1)).border = _THIN_BORDER
        delta_cell = ws.cell(row=row, column=4, value=round(summary.delta_pct, 1))
        delta_cell.border = _THIN_BORDER
        delta_cell.fill = _delta_fill(summary.delta_pct)
        for col in range(1, 5):
            ws.cell(row=row, column=col).alignment = _CENTER
        ws.cell(row=row, column=1).alignment = _LEFT
        row += 1
    return row


def _write_phase_summary(
    ws, row: int, report: ValidationReport, tolerance: float
) -> int:
    row = _header_row(ws, row, ["Phase", "Allocated PD", "Estimated PD", "Delta %", "Status"])
    for name, summary in report.per_phase_summary.items():
        ws.cell(row=row, column=1, value=name).border = _THIN_BORDER
        ws.cell(row=row, column=2, value=round(summary.allocated_pd, 1)).border = _THIN_BORDER
        ws.cell(row=row, column=3, value=round(summary.estimated_pd, 1)).border = _THIN_BORDER
        delta_cell = ws.cell(row=row, column=4, value=round(summary.delta_pct, 1))
        delta_cell.border = _THIN_BORDER
        delta_cell.fill = _delta_fill(summary.delta_pct)
        status = "OK" if summary.within_tolerance else "WARN"
        status_cell = ws.cell(row=row, column=5, value=status)
        status_cell.border = _THIN_BORDER
        status_cell.fill = (
            PatternFill("solid", fgColor="00B050") if summary.within_tolerance
            else PatternFill("solid", fgColor="FF0000")
        )
        status_cell.font = _FONT_WHITE_BOLD
        for col in range(1, 6):
            ws.cell(row=row, column=col).alignment = _CENTER
        ws.cell(row=row, column=1).alignment = _LEFT
        row += 1
    return row


def _write_month_summary(ws, row: int, report: ValidationReport) -> int:
    row = _header_row(ws, row, ["Month", "Total FTE", "Total PD", "", ""])
    for month, summary in report.per_month_summary.items():
        ws.cell(row=row, column=1, value=month).border = _THIN_BORDER
        ws.cell(row=row, column=2, value=round(summary.total_fte, 2)).border = _THIN_BORDER
        ws.cell(row=row, column=3, value=round(summary.total_pd, 1)).border = _THIN_BORDER
        for col in range(1, 4):
            ws.cell(row=row, column=col).alignment = _CENTER
        ws.cell(row=row, column=1).alignment = _LEFT
        row += 1
    return row


def _delta_fill(delta_pct: float) -> PatternFill:
    """Light green for small positive/negative deltas, red for large ones."""
    if abs(delta_pct) <= 5:
        return PatternFill("solid", fgColor="C6EFCE")   # light green
    if abs(delta_pct) <= 10:
        return PatternFill("solid", fgColor="FFEB9C")   # light amber
    return PatternFill("solid", fgColor="FFC7CE")       # light red


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _person_names_for(role) -> list[str]:
    """Mirror allocator._person_names without importing private symbol."""
    if role.count == 1:
        return [role.name]
    return [f"{role.name} #{i + 1}" for i in range(role.count)]


# ---------------------------------------------------------------------------
# Sheet 3 — Capacity Adjustments
# ---------------------------------------------------------------------------

_FILL_IN_BOUNDS  = PatternFill("solid", fgColor="C6EFCE")   # light green  — already OK
_FILL_ADJUSTED   = PatternFill("solid", fgColor="FFEB9C")   # light amber  — recommendation achieves bounds
_FILL_BEST_EFFORT = PatternFill("solid", fgColor="FFC7CE")  # light red    — best-effort only


def _write_capacity_adjustments_sheet(wb: Workbook, report: ValidationReport) -> None:
    """Write a 'Capacity Adjustments' sheet listing per-(team,phase) recommendations."""
    ws = wb.create_sheet("Capacity Adjustments")

    headers = [
        "Team", "Phase", "Est. PD",
        "Orig Cap PD", "Orig Delta %",
        "Rec Cap PD", "Rec Delta %",
        "In Bounds", "Adjustments",
    ]
    row = _header_row(ws, 1, headers)

    for s in report.capacity_adjustments:
        # Build adjustment text
        adj_parts: list[str] = []
        for adj in s.adjustments:
            if adj.recommended_count != adj.original_count:
                delta = adj.recommended_count - adj.original_count
                sign = "+" if delta > 0 else ""
                adj_parts.append(f"{adj.role_name}: count {sign}{delta}")
            if abs(adj.recommended_max_fte - adj.original_max_fte) > 1e-4:
                d = adj.recommended_max_fte - adj.original_max_fte
                sign = "+" if d > 0 else ""
                adj_parts.append(f"{adj.role_name}: fte {sign}{d:.2f}")
        adj_text = "; ".join(adj_parts) if adj_parts else "none"

        if s.within_tolerance:
            status_label = "YES"
            status_fill = _FILL_IN_BOUNDS
        elif s.adjustment_achievable:
            status_label = "ADJ"
            status_fill = _FILL_ADJUSTED
        else:
            status_label = "BEST"
            status_fill = _FILL_BEST_EFFORT

        values = [
            s.team_name,
            s.phase_name,
            round(s.estimated_pd, 1),
            round(s.original_capacity_pd, 1),
            round(s.original_delta_pct, 1),
            round(s.recommended_capacity_pd, 1),
            round(s.recommended_delta_pct, 1),
            status_label,
            adj_text,
        ]
        for col, val in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=val)
            cell.border = _THIN_BORDER
            cell.alignment = _CENTER
        ws.cell(row=row, column=1).alignment = _LEFT
        ws.cell(row=row, column=9).alignment = _LEFT

        # Colour the delta cells
        ws.cell(row=row, column=5).fill = _delta_fill(s.original_delta_pct)
        ws.cell(row=row, column=7).fill = _delta_fill(s.recommended_delta_pct)

        # Colour the status cell
        status_cell = ws.cell(row=row, column=8)
        status_cell.fill = status_fill
        status_cell.font = _FONT_BOLD

        row += 1

    # Column widths
    widths = [16, 16, 10, 13, 13, 12, 12, 10, 50]
    for col_idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width
