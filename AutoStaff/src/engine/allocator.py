"""Core allocation engine.

allocate(project) is a pure function: takes a validated ProjectInput and
returns (AllocationGrid, list[str]) — the staffing plan and any warnings.
"""
from __future__ import annotations

from src.config import AppConfig
from src.models.allocation import AllocationGrid, MonthAlloc
from src.models.project import ProjectInput
from src.models.team import Role
from src.engine.rules import (
    EffortToleranceRule,
    FullFtePreferenceRule,
    MaxAllocationRule,
    MinAllocationRule,
    PhaseBoundaryRule,
)


def allocate(project: ProjectInput) -> tuple[AllocationGrid, list[str]]:
    """Generate a staffing allocation grid from a validated project definition.

    Algorithm (per team/phase estimate):
    1. Distribute effort proportionally across roles (weighted by count × max_fte).
    2. For each individual, fill months at max_fte first (prefer_full_fte=True)
       or distribute evenly (prefer_full_fte=False).  Any remaining effort after
       full months is spread as a uniform taper across the remaining phase months,
       so allocation reduces gradually rather than dropping abruptly to zero.
    3. Apply MinAllocationRule to drop sub-threshold FTE values.
    4. Accumulate into the grid.
    5. Validate effort tolerance per (team, phase).

    After all estimates are processed:
    6. Validate MaxAllocationRule across the full grid.

    Months are always allocated left-to-right (chronological order): a role
    starts at full capacity at the beginning of a phase and tapers down toward
    the end, producing natural ramp-down profiles.

    Returns:
        A tuple of (AllocationGrid, warnings) where warnings is a list of
        human-readable strings describing constraint violations.
    """
    cfg = project.config
    grid = AllocationGrid()
    warnings: list[str] = []

    full_fte_rule = FullFtePreferenceRule()
    min_rule = MinAllocationRule(threshold=cfg.min_allocation)
    max_rule = MaxAllocationRule()
    tolerance_rule = EffortToleranceRule(tolerance_pct=cfg.effort_tolerance_pct)
    boundary_rule = PhaseBoundaryRule()

    # Pre-populate every person in every project month with 0.0 so the grid
    # is complete even for roles that have no estimate in a given month.
    all_months = project.timeline.all_months
    for team in project.teams:
        for role in team.roles:
            for person_name in _person_names(role):
                for month in all_months:
                    grid.set(person_name, month, 0.0)

    # Build a lookup: person_name → max_fte (for post-allocation validation)
    person_max_fte: dict[str, float] = {
        name: role.max_fte
        for team in project.teams
        for role in team.roles
        for name in _person_names(role)
    }

    # --- main allocation loop ---
    for est in project.estimates:
        team = project.team_by_name(est.team)
        phase = project.phase_by_name(est.phase)
        # Always allocate left-to-right: full FTE at the start of a phase,
        # tapering down toward the end.  This produces natural ramp-down
        # profiles (start strong, reduce over time) rather than forcing an
        # artificial ramp-up just before the phase boundary.
        alloc_months = phase.months()
        phase_months_set = set(alloc_months)
        label = f"{est.team}/{est.phase}"

        # Total capacity weight for proportional distribution across roles
        total_weight = sum(r.count * r.max_fte for r in team.roles)

        team_allocated_pd = 0.0

        for role in team.roles:
            role_effort = (
                est.effort_pd * (role.count * role.max_fte / total_weight)
                if total_weight > 0
                else 0.0
            )
            per_person_effort = role_effort / role.count if role.count > 0 else 0.0

            for person_name in _person_names(role):
                month_alloc = _allocate_person(
                    months=alloc_months,
                    role=role,
                    effort_pd=per_person_effort,
                    cfg=cfg,
                    full_fte_rule=full_fte_rule,
                )
                month_alloc = min_rule.apply(month_alloc)

                # Accumulate into grid (handles overlapping phases)
                for month, fte in month_alloc.items():
                    grid.set(person_name, month, grid.get(person_name, month) + fte)

                person_pd = sum(month_alloc.values()) * cfg.working_days_per_month
                team_allocated_pd += person_pd

                # Per-person rule checks
                if cfg.prefer_full_fte:
                    warnings.extend(full_fte_rule.validate(month_alloc, role.max_fte))
                warnings.extend(boundary_rule.validate(month_alloc, phase_months_set, person_name))

        # Effort tolerance check for this (team, phase) pair
        warnings.extend(tolerance_rule.validate(team_allocated_pd, est.effort_pd, label))

    # Post-allocation: check no person exceeds their max_fte in any month
    for person_name, max_fte in person_max_fte.items():
        all_alloc = {m: grid.get(person_name, m) for m in grid.months_for(person_name)}
        warnings.extend(max_rule.validate(all_alloc, max_fte, person_name))

    return grid, warnings


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _person_names(role: Role) -> list[str]:
    """Return the grid row name(s) for a role.

    Single-count roles use the bare role name; multi-count roles are numbered.
    """
    if role.count == 1:
        return [role.name]
    return [f"{role.name} #{i + 1}" for i in range(role.count)]


def _allocate_person(
    months: list[str],
    role: Role,
    effort_pd: float,
    cfg: AppConfig,
    full_fte_rule: FullFtePreferenceRule,
) -> MonthAlloc:
    """Return a {month: fte} dict for one person, given their share of effort."""
    if cfg.prefer_full_fte:
        return full_fte_rule.apply(
            months=months,
            max_fte=role.max_fte,
            effort_pd=effort_pd,
            working_days=cfg.working_days_per_month,
            min_allocation=cfg.min_allocation,
        )
    return _distribute_evenly(months, role.max_fte, effort_pd, cfg.working_days_per_month, cfg.min_allocation)


def _distribute_evenly(
    months: list[str],
    max_fte: float,
    effort_pd: float,
    working_days: float,
    min_allocation: float = 0.0,
) -> MonthAlloc:
    """Spread effort evenly across all months, capped at max_fte.

    If the per-month FTE would fall below min_allocation, the effort is
    concentrated into the first month at max(effort/WD, min_allocation)
    so that MinAllocationRule does not zero it out.
    """
    if not months or effort_pd <= 0:
        return {m: 0.0 for m in months}
    fte_per_month = effort_pd / (len(months) * working_days)
    if min_allocation > 0 and fte_per_month < min_allocation:
        # Too spread out — concentrate into the first month
        result = {m: 0.0 for m in months}
        result[months[0]] = round(min(max(effort_pd / working_days, min_allocation), max_fte), 4)
        return result
    return {m: round(min(fte_per_month, max_fte), 4) for m in months}
