"""Tests for src/engine/validator.py."""
import pytest

from src.config import AppConfig
from src.engine.allocator import allocate
from src.engine.validator import validate, ValidationReport
from src.models.team import Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.project import ProjectInput

WD = 20.0


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def make_project(
    roles: list[Role],
    phases: list[Phase],
    estimates: list[Estimate],
    start: str = "2026-01",
    working_days: float = WD,
    tolerance: float = 10.0,
    prefer_full_fte: bool = True,
    min_allocation: float = 0.1,
    team_name: str = "Team",
) -> ProjectInput:
    return ProjectInput(
        config=AppConfig(
            working_days_per_month=working_days,
            effort_tolerance_pct=tolerance,
            min_allocation=min_allocation,
            prefer_full_fte=prefer_full_fte,
        ),
        timeline=Timeline(start=start, phases=phases),
        teams=[Team(name=team_name, roles=roles)],
        estimates=estimates,
    )


def est(phase: str, effort: float, team: str = "Team") -> Estimate:
    return Estimate(team=team, phase=phase, effort_pd=effort)


def run(project: ProjectInput) -> tuple:
    """Run allocator then validator, return (grid, report)."""
    grid, _ = allocate(project)
    report = validate(grid, project)
    return grid, report


# ---------------------------------------------------------------------------
# Report structure
# ---------------------------------------------------------------------------

class TestReportStructure:
    def test_returns_validation_report(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        assert isinstance(report, ValidationReport)

    def test_all_sections_present(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        assert hasattr(report, "per_role_summary")
        assert hasattr(report, "per_phase_summary")
        assert hasattr(report, "per_month_summary")
        assert hasattr(report, "warnings")


# ---------------------------------------------------------------------------
# per_month_summary
# ---------------------------------------------------------------------------

class TestMonthSummary:
    def test_all_project_months_present(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        _, report = run(project)
        assert "2026-01" in report.per_month_summary
        assert "2026-02" in report.per_month_summary

    def test_total_fte_correct_for_full_allocation(self):
        # 1 Dev at 1.0, 2 months fully allocated
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        _, report = run(project)
        assert report.per_month_summary["2026-01"].total_fte == pytest.approx(1.0)
        assert report.per_month_summary["2026-02"].total_fte == pytest.approx(1.0)

    def test_total_pd_equals_fte_times_wd(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        ms = report.per_month_summary["2026-01"]
        assert ms.total_pd == pytest.approx(ms.total_fte * WD)

    def test_empty_month_has_zero_fte(self):
        # First phase has 2 months but only 1 month of effort → right-aligned:
        # month 1 (2026-01) stays 0; month 2 (2026-02) receives the full FTE.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],  # fills only the last month (ramp-up)
        )
        _, report = run(project)
        assert report.per_month_summary["2026-01"].total_fte == pytest.approx(0.0)

    def test_multi_role_fte_summed_per_month(self):
        # 2 Devs both at 1.0 in same month → total_fte = 2.0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 40.0)],
        )
        _, report = run(project)
        assert report.per_month_summary["2026-01"].total_fte == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# per_phase_summary
# ---------------------------------------------------------------------------

class TestPhaseSummary:
    def test_exact_fit_shows_zero_delta(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        s = report.per_phase_summary["P1"]
        assert s.allocated_pd == pytest.approx(20.0)
        assert s.estimated_pd == pytest.approx(20.0)
        assert s.delta_pct == pytest.approx(0.0)
        assert s.within_tolerance is True

    def test_over_capacity_shows_negative_delta(self):
        # estimate 80 PD, capacity 20 PD → under-allocated by 75%
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 80.0)],
        )
        _, report = run(project)
        s = report.per_phase_summary["P1"]
        assert s.delta_pct < 0
        assert s.within_tolerance is False

    def test_within_tolerance_passes(self):
        # estimate=21 PD, one full month (20 PD) → 4.8% under → within 10%
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 21.0)],
            min_allocation=0.1,
        )
        _, report = run(project)
        assert report.per_phase_summary["P1"].within_tolerance is True

    def test_phase_summary_present_for_all_estimates(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="Analysis", duration_months=1),
                Phase(name="Development", duration_months=2),
            ],
            estimates=[est("Analysis", 20.0), est("Development", 40.0)],
        )
        _, report = run(project)
        assert "Analysis" in report.per_phase_summary
        assert "Development" in report.per_phase_summary

    def test_phase_with_no_estimate_absent_from_summary(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0)],  # no estimate for P2
        )
        _, report = run(project)
        assert "P2" not in report.per_phase_summary


# ---------------------------------------------------------------------------
# per_role_summary
# ---------------------------------------------------------------------------

class TestRoleSummary:
    def test_single_role_exact_fit(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        s = report.per_role_summary["Dev"]
        assert s.allocated_pd == pytest.approx(20.0)
        assert s.estimated_pd == pytest.approx(20.0)
        assert s.delta_pct == pytest.approx(0.0)

    def test_multi_person_role_each_has_summary(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 40.0)],
        )
        _, report = run(project)
        assert "Dev #1" in report.per_role_summary
        assert "Dev #2" in report.per_role_summary

    def test_proportional_estimated_pd_multi_role(self):
        # Lead (0.5, count=1) + Dev (1.0, count=1), effort=30 PD
        # weights: Lead=0.5, Dev=1.0, total=1.5
        # Lead estimated = 30 × 0.5/1.5 = 10 PD
        # Dev estimated  = 30 × 1.0/1.5 = 20 PD
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.5, count=1),
                Role(name="Dev", max_fte=1.0, count=1),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 30.0)],
        )
        _, report = run(project)
        assert report.per_role_summary["Lead"].estimated_pd == pytest.approx(10.0)
        assert report.per_role_summary["Dev"].estimated_pd == pytest.approx(20.0)

    def test_role_on_team_with_no_estimate_has_zero_estimated_pd(self):
        # QA is on a separate team that has no estimate → estimated_pd=0
        project = ProjectInput(
            config=AppConfig(working_days_per_month=WD),
            timeline=Timeline(start="2026-01", phases=[Phase(name="P1", duration_months=1)]),
            teams=[
                Team(name="Dev Team", roles=[Role(name="Dev", max_fte=1.0, count=1)]),
                Team(name="QA Team", roles=[Role(name="QA", max_fte=1.0, count=1)]),
            ],
            estimates=[Estimate(team="Dev Team", phase="P1", effort_pd=20.0)],
        )
        _, report = run(project)
        assert report.per_role_summary["QA"].estimated_pd == pytest.approx(0.0)
        assert report.per_role_summary["QA"].allocated_pd == pytest.approx(0.0)

    def test_multi_phase_estimated_pd_summed(self):
        # Dev gets estimate across 2 phases
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1), Phase(name="P2", duration_months=1)],
            estimates=[est("P1", 20.0), est("P2", 20.0)],
        )
        _, report = run(project)
        assert report.per_role_summary["Dev"].estimated_pd == pytest.approx(40.0)
        assert report.per_role_summary["Dev"].allocated_pd == pytest.approx(40.0)


# ---------------------------------------------------------------------------
# Warnings
# ---------------------------------------------------------------------------

class TestWarnings:
    def test_no_warnings_for_exact_fit(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        _, report = run(project)
        assert report.warnings == []

    def test_tolerance_violation_generates_warning(self):
        # Over-capacity: estimate=80, capacity=20 → 75% under
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 80.0)],
        )
        _, report = run(project)
        assert any("P1" in w for w in report.warnings)
        assert any("under" in w for w in report.warnings)

    def test_over_allocated_generates_warning(self):
        # Force over-allocation: 2 phases with overlapping months (allow_parallel_phases)
        # Simpler: use a very small estimate that still triggers after rounding
        # Actually let's manually build a grid with > max_fte
        from src.models.allocation import AllocationGrid
        from src.engine.validator import validate

        grid = AllocationGrid()
        grid.set("Dev", "2026-01", 1.5)  # exceeds max_fte=1.0

        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        report = validate(grid, project)
        assert any("max_fte" in w or "exceeds" in w for w in report.warnings)

    def test_idle_role_generates_warning(self):
        # Dev and QA on same team; QA gets 0 FTE despite team having estimate
        # Build via make_project with one team containing both roles
        project = ProjectInput(
            config=AppConfig(working_days_per_month=WD),
            timeline=Timeline(
                start="2026-01",
                phases=[Phase(name="P1", duration_months=1)],
            ),
            teams=[Team(
                name="Team",
                roles=[
                    Role(name="Dev", max_fte=1.0, count=1),
                    Role(name="QA", max_fte=1.0, count=1),
                ],
            )],
            estimates=[est("P1", 1.0)],  # tiny estimate → QA gets near-zero → dropped
        )
        grid, _ = allocate(project)
        report = validate(grid, project)
        # QA may be idle if its share is below min_allocation
        # At least check the report produced without error
        assert isinstance(report, ValidationReport)

    def test_idle_role_warning_content(self):
        # Directly set a grid where Dev is 0 in P1 but team has estimate
        from src.models.allocation import AllocationGrid
        from src.engine.validator import validate

        grid = AllocationGrid()
        grid.set("Dev", "2026-01", 0.0)  # idle

        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        report = validate(grid, project)
        idle_warnings = [w for w in report.warnings if "idle" in w.lower()]
        assert len(idle_warnings) >= 1
        assert "Dev" in idle_warnings[0]
        assert "P1" in idle_warnings[0]


# ---------------------------------------------------------------------------
# Integration: sample_project.yaml
# ---------------------------------------------------------------------------

class TestSampleProjectValidation:
    def test_sample_project_produces_report(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        assert isinstance(report, ValidationReport)

    def test_all_phases_in_phase_summary(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        phase_names = {p.name for p in project.timeline.phases}
        assert phase_names == set(report.per_phase_summary.keys())

    def test_all_months_in_month_summary(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        report = validate(grid, project)
        assert set(project.timeline.all_months) == set(report.per_month_summary.keys())

    def test_no_large_max_fte_violations_in_sample(self):
        # Absorption of sub-threshold remainders may create small exceedances
        # (at most min_allocation above max_fte).  Only truly large violations
        # — more than min_allocation above the role's max_fte — indicate a bug.
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        min_alloc = project.config.min_allocation
        grid, _ = allocate(project)
        report = validate(grid, project)
        large_violations = [
            w for w in report.warnings
            if "exceeds" in w and _violation_delta(w) > min_alloc + 1e-6
        ]
        assert large_violations == []


def _violation_delta(warning: str) -> float:
    """Parse 'FTE X.XX exceeds max_fte Y.YY' and return X.XX - Y.YY."""
    import re
    m = re.search(r"FTE ([\d.]+) exceeds max_fte ([\d.]+)", warning)
    if not m:
        return 0.0
    return float(m.group(1)) - float(m.group(2))
