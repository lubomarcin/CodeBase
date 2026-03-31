"""Capacity adjustment engine.

CapacityAdjuster analyses each (team, phase) pair and recommends role-count
and max_fte changes that bring the team's theoretical maximum capacity within
the configured tolerance bounds relative to the effort estimate.

Two-stage workflow:
  1. recommend_adjustments(project)  — generates CapacityAdjustmentSummary objects
  2. apply_adjustments(project, summaries)  — returns a new ProjectInput with
     teams modified per recommendations (used in auto mode)

The algorithm prefers changing role counts (hire/release people) over adjusting
max_fte, because integer headcount is more intuitive.  When exact bounds cannot
be achieved with integer counts alone, max_fte is fine-tuned as a best-effort
fallback.

Per-phase independence: each (team, phase) is optimised separately.
apply_adjustments picks the maximum recommended capacity across all phases for
a team, ensuring the team can cover its most demanding phase.
"""
from __future__ import annotations

import math

from src.config import AppConfig
from src.models.allocation import CapacityAdjustmentSummary, RoleAdjustment
from src.models.project import ProjectInput
from src.models.team import Role, Team


class CapacityAdjuster:
    """Generate and optionally apply capacity adjustment recommendations."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    # ---------------------------------------------------------------------------
    # Public API
    # ---------------------------------------------------------------------------

    def recommend_adjustments(
        self,
        project: ProjectInput,
    ) -> list[CapacityAdjustmentSummary]:
        """Return one CapacityAdjustmentSummary per (team, phase) estimate pair.

        Only estimates with effort_pd > 0 are analysed; zero-effort pairs produce
        no adjustment recommendations and are excluded from the output.
        """
        summaries: list[CapacityAdjustmentSummary] = []
        wd = project.config.working_days_per_month

        for est in project.estimates:
            if est.effort_pd <= 0:
                continue
            team = project.team_by_name(est.team)
            phase = project.phase_by_name(est.phase)
            lower_pct, upper_pct = self._team_bounds(team)

            summary = self._recommend_for_team_phase(
                team=team,
                duration_months=phase.duration_months,
                phase_name=phase.name,
                estimated_pd=est.effort_pd,
                wd=wd,
                lower_bound_pct=lower_pct,
                upper_bound_pct=upper_pct,
            )
            summaries.append(summary)

        return summaries

    def apply_adjustments(
        self,
        project: ProjectInput,
        summaries: list[CapacityAdjustmentSummary],
    ) -> ProjectInput:
        """Return a new ProjectInput with teams modified based on *summaries*.

        For each team, the recommended role composition from the phase with the
        highest estimated effort is applied globally.  This ensures the team can
        cover its most demanding phase; over-capacity in lighter phases is
        acceptable and will be visible in the validation report.

        Only summaries that contain actual adjustments are considered.
        """
        # Group summaries by team, keeping only those with real adjustments.
        # Select the phase whose recommendation requires the highest total FTE per
        # month (count × max_fte).  This guarantees that the chosen team size is
        # large enough to cover every phase: if a short but intensive phase needs
        # more people per month than a longer phase with a larger total effort, the
        # short phase wins.  Using raw estimated_pd would silently under-size the
        # team for high-intensity short phases.
        team_candidate: dict[str, CapacityAdjustmentSummary] = {}
        for s in summaries:
            if not s.adjustments:
                continue
            existing = team_candidate.get(s.team_name)
            s_fte = sum(adj.recommended_count * adj.recommended_max_fte for adj in s.adjustments)
            if existing is None:
                team_candidate[s.team_name] = s
            else:
                ex_fte = sum(adj.recommended_count * adj.recommended_max_fte for adj in existing.adjustments)
                if s_fte > ex_fte:
                    team_candidate[s.team_name] = s

        new_teams: list[Team] = []
        for team in project.teams:
            candidate = team_candidate.get(team.name)
            if candidate is None:
                new_teams.append(team)
                continue

            adj_by_role = {a.role_name: a for a in candidate.adjustments}
            new_roles: list[Role] = []
            for role in team.roles:
                adj = adj_by_role.get(role.name)
                if adj is not None:
                    new_roles.append(
                        Role(
                            name=role.name,
                            count=adj.recommended_count,
                            max_fte=adj.recommended_max_fte,
                        )
                    )
                else:
                    new_roles.append(role)

            new_teams.append(
                Team(
                    name=team.name,
                    roles=new_roles,
                    capacity_adjustment=team.capacity_adjustment,
                )
            )

        return ProjectInput(
            config=project.config,
            timeline=project.timeline,
            teams=new_teams,
            estimates=project.estimates,
        )

    # ---------------------------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------------------------

    def _team_bounds(self, team: Team) -> tuple[float, float]:
        """Return (lower_bound_pct, upper_bound_pct) for *team*.

        Team-level config takes precedence over global defaults.
        """
        if team.capacity_adjustment is not None:
            return (
                team.capacity_adjustment.lower_bound_pct,
                team.capacity_adjustment.upper_bound_pct,
            )
        return self.config.lower_bound_pct, self.config.upper_bound_pct

    @staticmethod
    def _capacity_pd(roles: list[Role], duration_months: int, wd: float) -> float:
        """Maximum achievable person-days given roles, phase duration, and WD."""
        return sum(r.count * r.max_fte * duration_months * wd for r in roles)

    def _recommend_for_team_phase(
        self,
        team: Team,
        duration_months: int,
        phase_name: str,
        estimated_pd: float,
        wd: float,
        lower_bound_pct: float,
        upper_bound_pct: float,
    ) -> CapacityAdjustmentSummary:
        """Generate a single CapacityAdjustmentSummary for one (team, phase) pair."""
        original_capacity = self._capacity_pd(team.roles, duration_months, wd)
        orig_delta = _delta_pct(original_capacity, estimated_pd)

        target_low = estimated_pd * (1.0 - lower_bound_pct / 100.0)
        target_high = estimated_pd * (1.0 + upper_bound_pct / 100.0)
        within_tolerance = target_low <= original_capacity <= target_high

        if within_tolerance:
            return CapacityAdjustmentSummary(
                team_name=team.name,
                phase_name=phase_name,
                estimated_pd=round(estimated_pd, 2),
                original_capacity_pd=round(original_capacity, 2),
                recommended_capacity_pd=round(original_capacity, 2),
                original_delta_pct=round(orig_delta, 1),
                recommended_delta_pct=round(orig_delta, 1),
                within_tolerance=True,
                adjustments=[],
                adjustment_achievable=True,
            )

        # --- Phase 1: Scale role counts toward the binding tolerance bound ---
        #
        # Under-capacity (capacity < target_low):
        #   Scale to target_low and use ceiling so the resulting count is always
        #   enough to at least meet the lower bound.  Rounding to nearest (as
        #   previously used) can round *down*, producing a count that is still
        #   below target_low and can't be rescued by max_fte tuning alone.
        #
        # Over-capacity (capacity > target_high):
        #   Scale to target_high and use floor so we don't cut more people than
        #   needed and accidentally drop below target_low.
        if original_capacity < target_low:
            scale = target_low / original_capacity if original_capacity > 0 else 1.0
            count_rounder = math.ceil
        else:
            scale = target_high / original_capacity
            count_rounder = math.floor

        new_roles: list[Role] = []
        adjustments: list[RoleAdjustment] = []

        for role in team.roles:
            new_count = max(1, count_rounder(role.count * scale))
            new_roles.append(Role(name=role.name, count=new_count, max_fte=role.max_fte))
            adjustments.append(
                RoleAdjustment(
                    role_name=role.name,
                    original_count=role.count,
                    recommended_count=new_count,
                    original_max_fte=role.max_fte,
                    recommended_max_fte=role.max_fte,
                )
            )

        new_capacity = self._capacity_pd(new_roles, duration_months, wd)
        achievable = target_low <= new_capacity <= target_high

        # --- Phase 2 (best-effort): Fine-tune max_fte if still under-capacity ---
        # Only applied when count ceiling still leaves new_capacity below target_low
        # (an edge case that can occur when individual role max_fte is already < 1.0).
        #
        # Over-capacity after ceiling (new_capacity > target_high) is intentionally
        # accepted without reducing max_fte.  The allocator's sequential packing
        # assigns only estimated_pd worth of work, so actual allocation is always
        # correct: N-1 people fill to 1.0 FTE and the Nth person takes the remainder,
        # tapered at the phase start (first phase) or end (all other phases).
        if not achievable and new_capacity > 0 and new_capacity < target_low:
            fte_scale = target_low / new_capacity     # bring up toward lower bound
            adjusted_roles: list[Role] = []
            adjusted_adjs: list[RoleAdjustment] = []
            for role, adj in zip(new_roles, adjustments):
                # Round to 2 dp; stay within (0.0, 1.0]
                new_max_fte = round(min(1.0, max(0.1, role.max_fte * fte_scale)), 2)
                adjusted_roles.append(
                    Role(name=role.name, count=role.count, max_fte=new_max_fte)
                )
                adjusted_adjs.append(
                    RoleAdjustment(
                        role_name=adj.role_name,
                        original_count=adj.original_count,
                        recommended_count=adj.recommended_count,
                        original_max_fte=adj.original_max_fte,
                        recommended_max_fte=new_max_fte,
                    )
                )
            new_roles = adjusted_roles
            adjustments = adjusted_adjs
            new_capacity = self._capacity_pd(new_roles, duration_months, wd)
            achievable = target_low <= new_capacity <= target_high

        # Over-capacity after ceiling: the estimate is coverable — the allocator
        # will never assign more than estimated_pd regardless of spare capacity.
        if new_capacity >= target_low:
            achievable = True

        # Drop roles that ended up with no change at all
        final_adjustments = [
            adj
            for adj in adjustments
            if (
                adj.recommended_count != adj.original_count
                or abs(adj.recommended_max_fte - adj.original_max_fte) > 1e-4
            )
        ]

        rec_delta = _delta_pct(new_capacity, estimated_pd)
        return CapacityAdjustmentSummary(
            team_name=team.name,
            phase_name=phase_name,
            estimated_pd=round(estimated_pd, 2),
            original_capacity_pd=round(original_capacity, 2),
            recommended_capacity_pd=round(new_capacity, 2),
            original_delta_pct=round(orig_delta, 1),
            recommended_delta_pct=round(rec_delta, 1),
            within_tolerance=False,
            adjustments=final_adjustments,
            adjustment_achievable=achievable,
        )


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _delta_pct(capacity: float, estimated: float) -> float:
    if estimated == 0:
        return 0.0 if capacity == 0 else float("inf")
    return (capacity - estimated) / estimated * 100.0


def _round_half_up(x: float) -> int:
    """Round to nearest integer, ties go up (standard rounding)."""
    return math.floor(x + 0.5)
