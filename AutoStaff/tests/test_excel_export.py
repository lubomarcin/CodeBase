"""Tests for src/io/excel_export.py."""
import pytest
from openpyxl import load_workbook

from src.config import AppConfig
from src.engine.allocator import allocate
from src.engine.validator import validate
from src.io.excel_export import export_to_excel
from src.models.estimate import Estimate
from src.models.project import ProjectInput
from src.models.team import Role, Team
from src.models.timeline import Phase, Timeline


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_project(
    roles: list[Role],
    phases: list[Phase],
    estimates: list[Estimate],
    start: str = "2026-01",
    working_days: float = 20.0,
) -> ProjectInput:
    return ProjectInput(
        config=AppConfig(working_days_per_month=working_days),
        timeline=Timeline(start=start, phases=phases),
        teams=[Team(name="Team", roles=roles)],
        estimates=estimates,
    )


def est(phase: str, effort: float, team: str = "Team") -> Estimate:
    return Estimate(team=team, phase=phase, effort_pd=effort)


def run_and_export(project: ProjectInput, tmp_path) -> str:
    """Run allocation+validation, export to a temp file, return the path."""
    grid, _ = allocate(project)
    report = validate(grid, project)
    out = str(tmp_path / "output.xlsx")
    export_to_excel(grid, project, report, out)
    return out


# ---------------------------------------------------------------------------
# Sheet existence and structure
# ---------------------------------------------------------------------------

class TestSheets:
    def test_two_sheets_created(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        wb = load_workbook(path)
        assert "Allocation Grid" in wb.sheetnames
        assert "Summary" in wb.sheetnames

    def test_grid_sheet_is_first(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        wb = load_workbook(path)
        assert wb.sheetnames[0] == "Allocation Grid"


# ---------------------------------------------------------------------------
# Allocation Grid sheet
# ---------------------------------------------------------------------------

class TestGridSheet:
    def test_phase_banner_row_has_phase_name(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="Analysis", duration_months=2)],
            estimates=[est("Analysis", 40.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        # Row 1 is the phase banner — at least one cell should have "Analysis"
        row1_values = [ws.cell(row=1, column=c).value for c in range(1, 5)]
        assert "Analysis" in row1_values

    def test_month_headers_in_row_2(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        row2_values = [ws.cell(row=2, column=c).value for c in range(2, 5)]
        assert "2026-01" in row2_values
        assert "2026-02" in row2_values

    def test_role_names_in_column_a(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        col_a = [ws.cell(row=r, column=1).value for r in range(3, 6)]
        assert "Dev" in col_a

    def test_fte_values_in_data_rows(self, tmp_path):
        # 1 Dev, 1 month, full allocation → 1.0 FTE
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        # Find the Dev row (row 3) and its first data column (col 2)
        dev_row = None
        for r in range(3, ws.max_row + 1):
            if ws.cell(row=r, column=1).value == "Dev":
                dev_row = r
                break
        assert dev_row is not None
        fte_val = ws.cell(row=dev_row, column=2).value
        assert fte_val == pytest.approx(1.0, abs=0.05)

    def test_zero_fte_cells_are_empty(self, tmp_path):
        # First phase: 2 months, effort fills only 1 month → right-aligned ramp-up.
        # Month 1 (2026-01, column 2) stays empty; month 2 (2026-02) gets the FTE.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        dev_row = next(
            r for r in range(3, ws.max_row + 1)
            if ws.cell(row=r, column=1).value == "Dev"
        )
        # Column 2 = first month (2026-01) — should be empty due to ramp-up
        assert ws.cell(row=dev_row, column=2).value in (None, 0, 0.0)

    def test_multi_count_role_produces_separate_rows(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 40.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        col_a = [ws.cell(row=r, column=1).value for r in range(3, ws.max_row + 1)]
        assert "Dev #1" in col_a
        assert "Dev #2" in col_a

    def test_multi_phase_all_months_present(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="Analysis", duration_months=1),
                Phase(name="Dev", duration_months=2),
            ],
            estimates=[est("Analysis", 20.0), est("Dev", 40.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Allocation Grid"]
        row2 = [ws.cell(row=2, column=c).value for c in range(2, ws.max_column + 1)]
        assert "2026-01" in row2
        assert "2026-02" in row2
        assert "2026-03" in row2


# ---------------------------------------------------------------------------
# Summary sheet
# ---------------------------------------------------------------------------

class TestSummarySheet:
    def _all_values(self, ws) -> list:
        return [ws.cell(row=r, column=c).value
                for r in range(1, ws.max_row + 1)
                for c in range(1, ws.max_column + 1)]

    def test_role_name_in_summary(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Summary"]
        assert "Dev" in self._all_values(ws)

    def test_phase_name_in_summary(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="Alpha", duration_months=1)],
            estimates=[est("Alpha", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Summary"]
        assert "Alpha" in self._all_values(ws)

    def test_month_in_summary(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Summary"]
        assert "2026-01" in self._all_values(ws)

    def test_section_headers_present(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Summary"]
        values = self._all_values(ws)
        assert "Role Summary" in values
        assert "Phase Summary" in values
        assert "Month Summary" in values

    def test_ok_status_for_exact_fit(self, tmp_path):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        path = run_and_export(project, tmp_path)
        ws = load_workbook(path)["Summary"]
        assert "OK" in self._all_values(ws)


# ---------------------------------------------------------------------------
# Integration: sample_project.yaml
# ---------------------------------------------------------------------------

class TestSampleProject:
    def test_sample_project_exports_without_error(self, tmp_path):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        path = str(tmp_path / "sample_output.xlsx")
        export_to_excel(grid, project, report, path)
        wb = load_workbook(path)
        assert "Allocation Grid" in wb.sheetnames
        assert "Summary" in wb.sheetnames

    def test_sample_project_grid_has_correct_month_count(self, tmp_path):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        path = str(tmp_path / "sample_output.xlsx")
        export_to_excel(grid, project, report, path)
        ws = load_workbook(path)["Allocation Grid"]
        # Row 2 holds month labels starting at col 2
        months_in_sheet = [
            ws.cell(row=2, column=c).value
            for c in range(2, ws.max_column + 1)
            if ws.cell(row=2, column=c).value
        ]
        assert len(months_in_sheet) == len(project.timeline.all_months)

    def test_sample_project_all_roles_in_grid(self, tmp_path):
        from src.io.yaml_loader import load_project
        from src.io.excel_export import _person_names_for
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        path = str(tmp_path / "sample_output.xlsx")
        export_to_excel(grid, project, report, path)
        ws = load_workbook(path)["Allocation Grid"]
        col_a = {ws.cell(row=r, column=1).value for r in range(3, ws.max_row + 1)}
        expected = {
            name
            for team in project.teams
            for role in team.roles
            for name in _person_names_for(role)
        }
        assert expected.issubset(col_a)
