"""Integration tests for the capacity adjustment feature.

Covers end-to-end workflow: load project → detect misalignment →
recommend adjustments → optional auto-apply → allocate → validate →
report contains recommendations.

Also verifies backward compatibility: all existing behaviour is preserved
when capacity_adjustment_enabled=False.
"""
import pytest

from src.config import AppConfig
from src.engine.allocator import allocate
from src.engine.capacity_adjuster import CapacityAdjuster
from src.engine.validator import validate
from src.models.allocation import CapacityAdjustmentSummary
from src.models.team import CapacityAdjustmentConfig, Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.project import ProjectInput


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

WD = 20.0


def make_project(
    roles: list[Role],
    phases: list[Phase],
    estimates: list[Estimate],
    team_name: str = "Team",
    capacity_adjustment_enabled: bool = True,
    enable_pre_allocation_adjustment: bool = False,
    lower_bound_pct: float = 1.0,
    upper_bound_pct: float = 10.0,
    team_capacity_adj: CapacityAdjustmentConfig | None = None,
) -> ProjectInput:
    config = AppConfig(
        working_days_per_month=WD,
        effort_tolerance_pct=10.0,
        capacity_adjustment_enabled=capacity_adjustment_enabled,
        enable_pre_allocation_adjustment=enable_pre_allocation_adjustment,
        lower_bound_pct=lower_bound_pct,
        upper_bound_pct=upper_bound_pct,
    )
    return ProjectInput(
        config=config,
        timeline=Timeline(start="2026-01", phases=phases),
        teams=[
            Team(name=team_name, roles=roles, capacity_adjustment=team_capacity_adj)
        ],
        estimates=estimates,
    )


def est(phase: str, effort: float, team: str = "Team") -> Estimate:
    return Estimate(team=team, phase=phase, effort_pd=effort)


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------

class TestBackwardCompatibility:
    """With capacity_adjustment_enabled=False, nothing changes."""

    def test_report_has_no_capacity_adjustments_when_disabled(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],  # under-capacity without adjustment
            capacity_adjustment_enabled=False,
        )
        grid, _ = allocate(project)
        report = validate(grid, project)
        assert report.capacity_adjustments == []

    def test_allocator_output_unchanged_when_disabled(self):
        # Ensure the same project with feature disabled produces the exact same grid
        project_disabled = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 80.0)],
            capacity_adjustment_enabled=False,
        )
        project_enabled = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 80.0)],
            capacity_adjustment_enabled=True,
            enable_pre_allocation_adjustment=False,  # manual mode
        )
        grid_disabled, _ = allocate(project_disabled)
        grid_enabled, _ = allocate(project_enabled)

        for role_name in grid_disabled.roles():
            for month in grid_disabled.months_for(role_name):
                assert grid_disabled.get(role_name, month) == pytest.approx(
                    grid_enabled.get(role_name, month)
                )

    def test_existing_tests_pass_sample_project_with_disabled(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        # Default config has capacity_adjustment_enabled=False
        grid, warnings = allocate(project)
        report = validate(grid, project)
        assert report.capacity_adjustments == []


# ---------------------------------------------------------------------------
# Manual mode (feature enabled, auto-apply disabled)
# ---------------------------------------------------------------------------

class TestManualMode:
    """Recommendations are generated and included in report, teams unchanged."""

    def test_manual_mode_generates_summaries_in_report(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],  # needs 3 devs
            capacity_adjustment_enabled=True,
            enable_pre_allocation_adjustment=False,
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        grid, _ = allocate(project)
        report = validate(grid, project, capacity_adjustments=summaries)
        assert len(report.capacity_adjustments) == 1
        s = report.capacity_adjustments[0]
        assert s.team_name == "Team"
        assert s.phase_name == "P1"

    def test_manual_mode_teams_not_modified_in_allocation(self):
        # Original team: 1 dev; allocation must use only 1 dev
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 80.0)],
            capacity_adjustment_enabled=True,
            enable_pre_allocation_adjustment=False,
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        # Do NOT apply adjustments in manual mode
        grid, _ = allocate(project)
        # Grid should only have "Dev" (count=1), not "Dev #1"/"Dev #2"
        assert "Dev" in grid.roles()
        assert "Dev #1" not in grid.roles()

    def test_manual_mode_adjustments_show_correct_delta(self):
        # capacity = 1×1.0×1×20 = 20 PD, estimate = 60 PD → −66.7% under
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.original_delta_pct == pytest.approx(-66.7, abs=0.1)
        assert s.within_tolerance is False


# ---------------------------------------------------------------------------
# Automatic mode (feature enabled, auto-apply enabled)
# ---------------------------------------------------------------------------

class TestAutoMode:
    """Teams are modified before allocation when enable_pre_allocation_adjustment=True."""

    def test_auto_mode_increases_count_for_under_capacity(self):
        # 1 dev, estimate 60 PD → recommend 3 devs → apply → allocation uses 3 devs
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
            capacity_adjustment_enabled=True,
            enable_pre_allocation_adjustment=True,
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        adjusted_project = adjuster.apply_adjustments(project, summaries)

        # After adjustment, team should have 3 devs
        dev_role = adjusted_project.team_by_name("Team").roles[0]
        assert dev_role.count == 3

        # Allocation on adjusted project should produce grid with 3 people
        grid, _ = allocate(adjusted_project)
        assert "Dev #1" in grid.roles()
        assert "Dev #2" in grid.roles()
        assert "Dev #3" in grid.roles()

    def test_auto_mode_allocation_covers_estimate_better(self):
        # Original: 1 dev, 60 PD estimate → severely under-allocated
        # After adjustment: 3 devs → estimate fully covered
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        original_grid, _ = allocate(project)
        original_alloc = original_grid.get("Dev", "2026-01") * WD  # 20 PD

        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        adjusted = adjuster.apply_adjustments(project, summaries)
        adjusted_grid, _ = allocate(adjusted)

        # Sum FTE across all people in phase
        dev_roles = adjusted.teams[0].roles[0]
        from src.engine.allocator import _person_names
        total_pd = sum(
            adjusted_grid.get(name, "2026-01") * WD
            for name in _person_names(dev_roles)
        )
        assert total_pd > original_alloc

    def test_auto_mode_report_reflects_adjusted_state(self):
        # After adjustment, re-generated summaries should show within_tolerance or smaller delta
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = CapacityAdjuster(project.config)
        original_summaries = adjuster.recommend_adjustments(project)
        adjusted_project = adjuster.apply_adjustments(project, original_summaries)

        # Re-run recommendations on adjusted project
        new_summaries = adjuster.recommend_adjustments(adjusted_project)
        s = new_summaries[0]
        # After adjustment (3 devs), capacity = 60 PD = estimate → within tolerance
        assert s.within_tolerance is True


# ---------------------------------------------------------------------------
# End-to-end: sample_project.yaml
# ---------------------------------------------------------------------------

class TestSampleProjectIntegration:
    """Smoke tests against the real sample YAML file."""

    def test_sample_project_manual_mode_produces_summaries(self):
        from src.io.yaml_loader import load_project
        from pydantic import ValidationError

        project = load_project("data/sample_project.yaml")

        # Temporarily enable capacity adjustment by creating a modified config
        new_config = AppConfig(
            working_days_per_month=project.config.working_days_per_month,
            effort_tolerance_pct=project.config.effort_tolerance_pct,
            min_allocation=project.config.min_allocation,
            prefer_full_fte=project.config.prefer_full_fte,
            capacity_adjustment_enabled=True,
            lower_bound_pct=1.0,
            upper_bound_pct=10.0,
        )
        adjusted_project = ProjectInput(
            config=new_config,
            timeline=project.timeline,
            teams=project.teams,
            estimates=project.estimates,
        )

        adjuster = CapacityAdjuster(adjusted_project.config)
        summaries = adjuster.recommend_adjustments(adjusted_project)

        # One summary per estimate
        assert len(summaries) == len(adjusted_project.estimates)

        # Each summary has the correct team/phase names
        estimate_keys = {(e.team, e.phase) for e in adjusted_project.estimates}
        summary_keys = {(s.team_name, s.phase_name) for s in summaries}
        assert summary_keys == estimate_keys

    def test_sample_project_disabled_produces_no_summaries(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        # Default config: capacity_adjustment_enabled=False
        grid, _ = allocate(project)
        report = validate(grid, project)
        assert report.capacity_adjustments == []

    def test_sample_project_summaries_have_valid_structure(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        new_config = AppConfig(
            working_days_per_month=project.config.working_days_per_month,
            effort_tolerance_pct=project.config.effort_tolerance_pct,
            min_allocation=project.config.min_allocation,
            prefer_full_fte=project.config.prefer_full_fte,
            capacity_adjustment_enabled=True,
        )
        project = ProjectInput(
            config=new_config,
            timeline=project.timeline,
            teams=project.teams,
            estimates=project.estimates,
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)

        for s in summaries:
            assert isinstance(s, CapacityAdjustmentSummary)
            assert s.estimated_pd > 0
            assert s.original_capacity_pd >= 0
            assert s.recommended_capacity_pd >= 0
            # Adjustments must reference valid role names
            team = project.team_by_name(s.team_name)
            role_names = {r.name for r in team.roles}
            for adj in s.adjustments:
                assert adj.role_name in role_names
                assert adj.recommended_count >= 1
                assert 0.0 < adj.recommended_max_fte <= 1.0


# ---------------------------------------------------------------------------
# Report integration: capacity_adjustments flows through validate()
# ---------------------------------------------------------------------------

class TestValidatorIntegration:
    """validate() correctly stores capacity_adjustments in the report."""

    def test_validate_with_no_adjustments_has_empty_list(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        grid, _ = allocate(project)
        report = validate(grid, project)
        assert report.capacity_adjustments == []

    def test_validate_passes_adjustments_into_report(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = CapacityAdjuster(project.config)
        summaries = adjuster.recommend_adjustments(project)
        grid, _ = allocate(project)
        report = validate(grid, project, capacity_adjustments=summaries)
        assert len(report.capacity_adjustments) == 1
        assert report.capacity_adjustments[0].phase_name == "P1"

    def test_validate_existing_fields_unaffected(self):
        # Adding capacity_adjustments must not change per_role, per_phase, per_month
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        grid, _ = allocate(project)
        report_base = validate(grid, project)
        report_with_adj = validate(grid, project, capacity_adjustments=[])
        assert report_base.per_role_summary == report_with_adj.per_role_summary
        assert report_base.per_phase_summary == report_with_adj.per_phase_summary
        assert report_base.per_month_summary == report_with_adj.per_month_summary
        assert report_base.warnings == report_with_adj.warnings
