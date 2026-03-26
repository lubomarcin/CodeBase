"""Post-allocation validator.

validate(grid, project) inspects a completed AllocationGrid against the
original ProjectInput and returns a structured ValidationReport containing
per-role, per-phase, and per-month summaries, plus a list of warnings.
"""
from __future__ import annotations

from pydantic import BaseModel

from src.config import AppConfig
from src.models.allocation import AllocationGrid, CapacityAdjustmentSummary
from src.models.project import ProjectInput
from src.models.team import Role
from src.engine.allocator import _person_names


# ---------------------------------------------------------------------------
# Report data models
# ---------------------------------------------------------------------------

class RoleSummary(BaseModel):
    """Allocation summary for one person (grid row)."""

    allocated_pd: float   # total person-days staffed across all months
    estimated_pd: float   # proportional share of team estimates across all phases
    delta_pct: float      # (allocated - estimated) / estimated × 100


class PhaseSummary(BaseModel):
    """Allocation summary for one project phase (aggregated across all teams)."""

    allocated_pd: float
    estimated_pd: float
    delta_pct: float
    within_tolerance: bool


class MonthSummary(BaseModel):
    """Total headcount and person-days for one calendar month."""

    total_fte: float   # sum of all role FTE values in this month
    total_pd: float    # total_fte × working_days_per_month


class ValidationReport(BaseModel):
    """Full validation output from the post-allocation check."""

    per_role_summary: dict[str, RoleSummary]
    per_phase_summary: dict[str, PhaseSummary]
    per_month_summary: dict[str, MonthSummary]
    warnings: list[str]
    capacity_adjustments: list[CapacityAdjustmentSummary] = []


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def validate(
    grid: AllocationGrid,
    project: ProjectInput,
    capacity_adjustments: list[CapacityAdjustmentSummary] | None = None,
) -> ValidationReport:
    """Inspect a completed AllocationGrid and return a structured report.

    Summaries produced:
    - per_role_summary   : allocated vs estimated PD per person, with delta %
    - per_phase_summary  : allocated vs estimated PD per phase (all teams), pass/fail
    - per_month_summary  : total FTE and PD per calendar month

    Warnings generated:
    - Effort tolerance violations (per phase)
    - max_fte violations (per role/month)
    - Idle roles in phases where their team has an estimate

    Args:
        grid:                 Completed allocation grid from allocate().
        project:              Validated project definition.
        capacity_adjustments: Optional list from CapacityAdjuster.recommend_adjustments();
                              included verbatim in the report for downstream rendering.
    """
    cfg = project.config
    wd = cfg.working_days_per_month

    per_month_summary = _month_summary(grid, project, wd)
    per_role_estimated = _role_estimated_pd(project)
    per_role_summary = _role_summary(grid, project, per_role_estimated, wd)
    per_phase_summary = _phase_summary(grid, project, wd, cfg)
    warnings = _collect_warnings(grid, project, per_phase_summary, cfg)

    return ValidationReport(
        per_role_summary=per_role_summary,
        per_phase_summary=per_phase_summary,
        per_month_summary=per_month_summary,
        warnings=warnings,
        capacity_adjustments=capacity_adjustments or [],
    )


# ---------------------------------------------------------------------------
# Summary builders
# ---------------------------------------------------------------------------

def _month_summary(
    grid: AllocationGrid,
    project: ProjectInput,
    wd: float,
) -> dict[str, MonthSummary]:
    result: dict[str, MonthSummary] = {}
    for month in project.timeline.all_months:
        total_fte = round(grid.total_fte_for_month(month), 4)
        result[month] = MonthSummary(
            total_fte=total_fte,
            total_pd=round(total_fte * wd, 2),
        )
    return result


def _role_estimated_pd(project: ProjectInput) -> dict[str, float]:
    """Compute each person's proportional share of team estimates (sum across all phases)."""
    estimated: dict[str, float] = {
        name: 0.0
        for team in project.teams
        for role in team.roles
        for name in _person_names(role)
    }
    for est in project.estimates:
        team = project.team_by_name(est.team)
        total_weight = sum(r.count * r.max_fte for r in team.roles)
        for role in team.roles:
            role_effort = (
                est.effort_pd * (role.count * role.max_fte / total_weight)
                if total_weight > 0
                else 0.0
            )
            per_person = role_effort / role.count if role.count > 0 else 0.0
            for name in _person_names(role):
                estimated[name] += per_person
    return estimated


def _role_summary(
    grid: AllocationGrid,
    project: ProjectInput,
    per_role_estimated: dict[str, float],
    wd: float,
) -> dict[str, RoleSummary]:
    result: dict[str, RoleSummary] = {}
    for team in project.teams:
        for role in team.roles:
            for name in _person_names(role):
                allocated = grid.total_pd_for_role(name, wd)
                estimated = per_role_estimated.get(name, 0.0)
                result[name] = RoleSummary(
                    allocated_pd=round(allocated, 2),
                    estimated_pd=round(estimated, 2),
                    delta_pct=round(_delta_pct(allocated, estimated), 1),
                )
    return result


def _phase_summary(
    grid: AllocationGrid,
    project: ProjectInput,
    wd: float,
    cfg: AppConfig,
) -> dict[str, PhaseSummary]:
    """Aggregate allocated vs estimated PD per phase across all teams."""
    # Accumulate: a phase may have estimates from multiple teams
    phase_allocated: dict[str, float] = {}
    phase_estimated: dict[str, float] = {}

    for est in project.estimates:
        team = project.team_by_name(est.team)
        phase = project.phase_by_name(est.phase)
        months = phase.months()

        # Sum FTE × WD for every person in this team across the phase months
        team_allocated = sum(
            grid.get(name, month) * wd
            for role in team.roles
            for name in _person_names(role)
            for month in months
        )

        phase_allocated[est.phase] = phase_allocated.get(est.phase, 0.0) + team_allocated
        phase_estimated[est.phase] = phase_estimated.get(est.phase, 0.0) + est.effort_pd

    result: dict[str, PhaseSummary] = {}
    for phase_name, estimated in phase_estimated.items():
        allocated = phase_allocated[phase_name]
        dp = _delta_pct(allocated, estimated)
        result[phase_name] = PhaseSummary(
            allocated_pd=round(allocated, 2),
            estimated_pd=round(estimated, 2),
            delta_pct=round(dp, 1),
            within_tolerance=abs(dp) <= cfg.effort_tolerance_pct,
        )
    return result


# ---------------------------------------------------------------------------
# Warning generation
# ---------------------------------------------------------------------------

def _collect_warnings(
    grid: AllocationGrid,
    project: ProjectInput,
    per_phase_summary: dict[str, PhaseSummary],
    cfg: AppConfig,
) -> list[str]:
    warnings: list[str] = []

    # 1. Effort tolerance violations (per phase)
    for phase_name, summary in per_phase_summary.items():
        if not summary.within_tolerance:
            direction = "over" if summary.delta_pct > 0 else "under"
            warnings.append(
                f"Phase '{phase_name}': {direction}-allocated by "
                f"{abs(summary.delta_pct):.1f}% "
                f"(staffed {summary.allocated_pd:.1f} PD vs "
                f"estimated {summary.estimated_pd:.1f} PD, "
                f"tolerance +-{cfg.effort_tolerance_pct:.0f}%)"
            )

    # 2. max_fte violations (per person per month)
    person_max_fte: dict[str, float] = {
        name: role.max_fte
        for team in project.teams
        for role in team.roles
        for name in _person_names(role)
    }
    for name, max_fte in person_max_fte.items():
        for month in grid.months_for(name):
            fte = grid.get(name, month)
            if fte > max_fte + 1e-9:
                warnings.append(
                    f"'{name}' [{month}]: FTE {fte:.2f} exceeds max_fte {max_fte:.2f}"
                )

    # 3. Idle roles — person has 0 FTE across an entire phase where their team has an estimate
    for est in project.estimates:
        team = project.team_by_name(est.team)
        phase = project.phase_by_name(est.phase)
        months = phase.months()
        for role in team.roles:
            for name in _person_names(role):
                if all(grid.get(name, m) == 0.0 for m in months):
                    warnings.append(
                        f"'{name}' is idle in phase '{est.phase}' "
                        f"(team '{est.team}' has estimate of {est.effort_pd:.0f} PD)"
                    )

    return warnings


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _delta_pct(allocated: float, estimated: float) -> float:
    if estimated == 0:
        return 0.0 if allocated == 0 else float("inf")
    return (allocated - estimated) / estimated * 100
