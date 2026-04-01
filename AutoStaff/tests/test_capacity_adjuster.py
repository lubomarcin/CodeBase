"""Tests for src/engine/capacity_adjuster.py.

Covers: single-role adjustment, multi-role proportional adjustment,
tolerance bound enforcement, team-level config overrides, best-effort
scenarios where exact bounds cannot be achieved.
"""
import pytest

from src.config import AppConfig
from src.engine.capacity_adjuster import CapacityAdjuster, _delta_pct, _round_half_up
from src.models.team import CapacityAdjustmentConfig, Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.project import ProjectInput


# ---------------------------------------------------------------------------
# Constants and shared helpers
# ---------------------------------------------------------------------------

WD = 20.0   # working days per month — keeps maths simple


def make_config(
    lower_bound_pct: float = 1.0,
    upper_bound_pct: float = 10.0,
    capacity_adjustment_enabled: bool = True,
    enable_pre_allocation_adjustment: bool = False,
) -> AppConfig:
    return AppConfig(
        working_days_per_month=WD,
        effort_tolerance_pct=10.0,
        capacity_adjustment_enabled=capacity_adjustment_enabled,
        enable_pre_allocation_adjustment=enable_pre_allocation_adjustment,
        lower_bound_pct=lower_bound_pct,
        upper_bound_pct=upper_bound_pct,
    )


def make_project(
    roles: list[Role],
    phases: list[Phase],
    estimates: list[Estimate],
    team_name: str = "Team",
    team_capacity_adj: CapacityAdjustmentConfig | None = None,
    lower_bound_pct: float = 1.0,
    upper_bound_pct: float = 10.0,
) -> ProjectInput:
    return ProjectInput(
        config=make_config(lower_bound_pct=lower_bound_pct, upper_bound_pct=upper_bound_pct),
        timeline=Timeline(start="2026-01", phases=phases),
        teams=[Team(name=team_name, roles=roles, capacity_adjustment=team_capacity_adj)],
        estimates=estimates,
    )


def est(phase: str, effort: float, team: str = "Team") -> Estimate:
    return Estimate(team=team, phase=phase, effort_pd=effort)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

class TestHelpers:
    def test_delta_pct_positive(self):
        assert _delta_pct(110.0, 100.0) == pytest.approx(10.0)

    def test_delta_pct_negative(self):
        assert _delta_pct(90.0, 100.0) == pytest.approx(-10.0)

    def test_delta_pct_zero_estimate_zero_capacity(self):
        assert _delta_pct(0.0, 0.0) == pytest.approx(0.0)

    def test_delta_pct_zero_estimate_nonzero_capacity(self):
        assert _delta_pct(10.0, 0.0) == float("inf")

    def test_round_half_up(self):
        assert _round_half_up(1.5) == 2
        assert _round_half_up(2.5) == 3
        assert _round_half_up(1.4) == 1
        assert _round_half_up(1.6) == 2


# ---------------------------------------------------------------------------
# Single-role adjustment
# ---------------------------------------------------------------------------

class TestSingleRoleAdjustment:
    """CapacityAdjuster with a single-role team."""

    def _adjuster(self, **kwargs) -> CapacityAdjuster:
        return CapacityAdjuster(make_config(**kwargs))

    def test_within_bounds_produces_no_adjustments(self):
        # capacity = 1 role × 1.0 FTE × 1 month × 20 WD = 20 PD; estimate = 20 PD → exact
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        adjuster = self._adjuster()
        summaries = adjuster.recommend_adjustments(project)
        assert len(summaries) == 1
        s = summaries[0]
        assert s.within_tolerance is True
        assert s.adjustments == []
        assert s.adjustment_achievable is True

    def test_under_capacity_recommends_more_people(self):
        # capacity = 1 × 1.0 × 1 × 20 = 20 PD; estimate = 60 PD → 3× under
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = self._adjuster()
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False
        assert len(s.adjustments) == 1
        adj = s.adjustments[0]
        assert adj.original_count == 1
        assert adj.recommended_count == 3  # 60/20 = 3.0

    def test_over_capacity_recommends_fewer_people(self):
        # capacity = 3 × 1.0 × 2 × 20 = 120 PD; estimate = 20 PD → 6× over
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=3)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],
        )
        adjuster = self._adjuster()
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False
        adj = s.adjustments[0]
        assert adj.recommended_count < adj.original_count
        # Recommended capacity should be closer to estimate
        assert abs(s.recommended_delta_pct) < abs(s.original_delta_pct)

    def test_recommended_capacity_within_bounds(self):
        # capacity = 1 × 1.0 × 3 × 20 = 60 PD; estimate = 120 PD → scale to 2 people
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=3)],
            estimates=[est("P1", 120.0)],
        )
        adjuster = self._adjuster()
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        # recommended_capacity should be in [-1%, +10%] of 120
        assert -1.0 <= s.recommended_delta_pct <= 10.0 or s.adjustment_achievable

    def test_small_over_capacity_within_upper_bound_is_ok(self):
        # capacity = 22 PD; estimate = 20 PD → +10% = within upper bound of 10%
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 18.0)],    # capacity=20, upper bound = 18×1.10=19.8 → just over
            upper_bound_pct=15.0,
        )
        adjuster = CapacityAdjuster(make_config(upper_bound_pct=15.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        # 20 PD capacity vs 18 PD estimate = +11.1%; upper bound = 15% → within
        assert s.within_tolerance is True

    def test_min_count_is_one(self):
        # Even if estimate is tiny, count should never go below 1
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=10)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 1.0)],  # very low estimate
        )
        adjuster = self._adjuster()
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        for adj in s.adjustments:
            assert adj.recommended_count >= 1


# ---------------------------------------------------------------------------
# Multi-role adjustment
# ---------------------------------------------------------------------------

class TestMultiRoleAdjustment:
    """CapacityAdjuster with multi-role teams."""

    def test_all_roles_scaled_proportionally(self):
        # Team: Lead (0.8×1) + Dev (1.0×2); capacity = (0.8+2.0)×20=56 PD
        # estimate = 112 PD → scale ×2
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.8, count=1),
                Role(name="Dev", max_fte=1.0, count=2),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 112.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        adj_by_role = {a.role_name: a for a in s.adjustments}
        # Lead: 1 × 2 = 2, Dev: 2 × 2 = 4
        assert adj_by_role["Lead"].recommended_count == 2
        assert adj_by_role["Dev"].recommended_count == 4

    def test_multi_role_recommended_capacity_improves_delta(self):
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.5, count=1),
                Role(name="Dev", max_fte=1.0, count=1),
            ],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 200.0)],  # current capacity = (0.5+1.0)×2×20=60 → way under
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert abs(s.recommended_delta_pct) < abs(s.original_delta_pct)

    def test_no_adjustments_when_all_roles_within_bounds(self):
        # capacity = (0.8+1.0)×1×20 = 36 PD; estimate = 35 PD → +2.9% within [−1%, +10%]
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.8, count=1),
                Role(name="Dev", max_fte=1.0, count=1),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 35.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is True
        assert s.adjustments == []


# ---------------------------------------------------------------------------
# Tolerance bound enforcement
# ---------------------------------------------------------------------------

class TestToleranceBounds:
    """Lower and upper bound configuration."""

    def test_symmetric_tight_bounds_trigger_adjustment(self):
        # capacity = 22 PD; estimate = 20 PD → +10% exactly at default upper (10%)
        # With tighter upper_bound_pct=5%, the 10% delta exceeds bound
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 18.0)],   # capacity=20, delta=+11.1%
            upper_bound_pct=5.0,
        )
        adjuster = CapacityAdjuster(make_config(upper_bound_pct=5.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False

    def test_wide_bounds_suppress_adjustment(self):
        # capacity = 20 PD; estimate = 10 PD → +100% over → within 200% upper
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 10.0)],
            upper_bound_pct=100.0,
        )
        adjuster = CapacityAdjuster(make_config(upper_bound_pct=100.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is True

    def test_lower_bound_triggers_when_capacity_too_low(self):
        # capacity = 19.0 PD; estimate = 20 PD → −5%, lower_bound = 1% → out of bounds
        project = make_project(
            roles=[Role(name="Dev", max_fte=0.95, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
            lower_bound_pct=1.0,
        )
        adjuster = CapacityAdjuster(make_config(lower_bound_pct=1.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        # 0.95 × 1 × 20 = 19 PD vs 20 PD → −5% < −1% lower bound
        assert s.within_tolerance is False

    def test_custom_asymmetric_bounds(self):
        # lower=5%, upper=50%: capacity 90 PD vs estimate 100 PD → −10% < −5% → out
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 22.0)],   # capacity=20 → −9.1%
            lower_bound_pct=5.0,
            upper_bound_pct=50.0,
        )
        adjuster = CapacityAdjuster(make_config(lower_bound_pct=5.0, upper_bound_pct=50.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False  # −9.1% < −5% lower bound


# ---------------------------------------------------------------------------
# Team-level config overrides
# ---------------------------------------------------------------------------

class TestConfigOverrides:
    """Team-level CapacityAdjustmentConfig overrides global AppConfig bounds."""

    def test_team_bounds_override_global(self):
        # Global upper=5%; team has upper=50%
        # capacity=20 PD, estimate=18 PD → +11.1% over
        # Global: 20 > 18×1.05=18.9 → out of bounds → would trigger adjustment
        # Team:   20 < 18×1.50=27.0 → within team upper bound → no adjustment
        team_adj = CapacityAdjustmentConfig(lower_bound_pct=1.0, upper_bound_pct=50.0)
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 18.0)],
            team_capacity_adj=team_adj,
            lower_bound_pct=1.0,
            upper_bound_pct=5.0,   # global tight bound would trigger without team override
        )
        adjuster = CapacityAdjuster(make_config(lower_bound_pct=1.0, upper_bound_pct=5.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        # With global upper (5%), +11.1% would be out-of-bounds
        # With team upper (50%), +11.1% is within → in bounds
        assert s.within_tolerance is True

    def test_team_bounds_tighter_than_global_trigger_adjustment(self):
        # Global upper=50%, team upper=5%; capacity=20 PD, estimate=18 PD → +11.1%
        # +11.1% < 50% global → OK globally, but > 5% team bound → triggers adjustment
        team_adj = CapacityAdjustmentConfig(lower_bound_pct=1.0, upper_bound_pct=5.0)
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 18.0)],
            team_capacity_adj=team_adj,
            lower_bound_pct=1.0,
            upper_bound_pct=50.0,   # global would not trigger
        )
        adjuster = CapacityAdjuster(make_config(lower_bound_pct=1.0, upper_bound_pct=50.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False   # team bound triggered

    def test_team_without_override_uses_global_bounds(self):
        # No team capacity_adjustment; global lower=1%, upper=10%
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],   # exact match → within bounds
            team_capacity_adj=None,
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        assert summaries[0].within_tolerance is True


# ---------------------------------------------------------------------------
# Best-effort scenarios
# ---------------------------------------------------------------------------

class TestBestEffort:
    """Scenarios where exact bounds are hard to achieve with integer counts."""

    def test_best_effort_report_when_count_rounding_misses(self):
        # Very small team (1 person) and estimate that would need fractional people.
        # count=1, max_fte=1.0, 1 month: capacity=20; estimate=15 → −25% under lower 1%
        # but can't go below count=1; max_fte adjustment needed
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 15.0)],  # over-capacity: 20 vs 15 → +33.3%
            upper_bound_pct=10.0,
        )
        adjuster = CapacityAdjuster(make_config(upper_bound_pct=10.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        # Can't reduce count below 1, so must use max_fte adjustment
        assert s.within_tolerance is False
        # adjustment_achievable may be True if max_fte fine-tuning succeeds
        # recommended_delta_pct should be much better than original
        assert abs(s.recommended_delta_pct) <= abs(s.original_delta_pct)

    def test_best_effort_does_not_exceed_max_fte_one(self):
        # Under-capacity: estimate 40 PD, capacity 20 PD, 1 person — would need 2 but rounded.
        # Scale: 2 exactly; max_fte stays 1.0, recommended_max_fte ≤ 1.0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 40.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        for adj in s.adjustments:
            assert adj.recommended_max_fte <= 1.0

    def test_achievable_flag_true_when_estimate_coverable(self):
        # count=1, capacity=20, estimate=15, upper_bound=10%
        # Count cannot go below 1; capacity stays above target_high (+33%).
        # achievable=True because the team CAN cover the estimate — the allocator
        # assigns only 15 PD regardless of the spare capacity headroom.
        # max_fte is NOT reduced: sequential packing handles the partial allocation.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 15.0)],
        )
        adjuster = CapacityAdjuster(make_config(upper_bound_pct=10.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False            # capacity exceeds upper bound
        assert s.adjustment_achievable is True        # estimate IS coverable
        assert s.adjustments == []                    # count can't go lower; no change made
        # recommended_delta reflects true over-capacity (not forced within bounds)
        assert s.recommended_delta_pct == pytest.approx(s.original_delta_pct)

    def test_over_capacity_after_ceiling_preserves_max_fte(self):
        # estimate=32 PD, capacity=20 PD (1 person × 1.0 FTE × 1 month × 20 WD).
        # Phase 1: ceil(31.36/20) = 2 people → new_capacity=40 PD > target_high=35.2.
        # Phase 2 must NOT reduce max_fte — keep 1.0 so the allocator can pack
        # Person #1 at 1.0 FTE and Person #2 at the remainder.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 32.0)],
            lower_bound_pct=2.0,
            upper_bound_pct=10.0,
        )
        adjuster = CapacityAdjuster(make_config(lower_bound_pct=2.0, upper_bound_pct=10.0))
        summaries = adjuster.recommend_adjustments(project)
        s = summaries[0]
        assert s.within_tolerance is False
        assert s.adjustment_achievable is True
        adj_by_role = {a.role_name: a for a in s.adjustments}
        assert adj_by_role["Dev"].recommended_count == 2
        assert adj_by_role["Dev"].recommended_max_fte == pytest.approx(1.0)

    def test_zero_effort_estimate_skipped(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 0.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        assert summaries == []


# ---------------------------------------------------------------------------
# Multi-phase recommendations
# ---------------------------------------------------------------------------

class TestMultiPhase:
    """Multiple phases produce separate summaries."""

    def test_each_phase_has_own_summary(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=2),
            ],
            estimates=[est("P1", 20.0), est("P2", 40.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        assert len(summaries) == 2
        phase_names = {s.phase_name for s in summaries}
        assert phase_names == {"P1", "P2"}

    def test_phases_with_different_demands_produce_different_recommendations(self):
        # P1: 1-month, estimate=20 → capacity exactly 20, within bounds
        # P2: 1-month, estimate=100 → capacity 20, way under → adjustment needed
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0), est("P2", 100.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        summary_map = {s.phase_name: s for s in summaries}
        assert summary_map["P1"].within_tolerance is True
        assert summary_map["P2"].within_tolerance is False


# ---------------------------------------------------------------------------
# apply_adjustments
# ---------------------------------------------------------------------------

class TestApplyAdjustments:
    """apply_adjustments modifies team composition in the returned ProjectInput."""

    def test_apply_increases_count_for_under_capacity(self):
        # 1 dev, estimate 60 PD, capacity 20 → recommended 3 devs
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        dev_role = new_project.team_by_name("Team").roles[0]
        assert dev_role.count == 3

    def test_apply_with_no_adjustments_returns_unchanged_teams(self):
        # Exact fit → no adjustments → teams unchanged
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        dev_role = new_project.team_by_name("Team").roles[0]
        assert dev_role.count == 1

    def test_apply_picks_most_demanding_phase_recommendation(self):
        # P1: 1-month, estimate=20 → no change needed (within tolerance, no adjustments)
        # P2: 1-month, estimate=80 → needs 4 devs (highest required FTE per month)
        # apply should use the P2 recommendation
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0), est("P2", 80.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        dev_role = new_project.team_by_name("Team").roles[0]
        assert dev_role.count == 4   # matches P2 recommendation

    def test_apply_picks_phase_with_highest_required_fte_not_highest_effort(self):
        # P1: 10-month, estimate=900 PD → needs ceil(891/200)=5 devs, max_fte≈0.90 → total FTE=4.5
        # P2: 1-month,  estimate=80 PD  → needs ceil(79.2/20)=4 devs, max_fte=1.0  → total FTE=4.0
        # P1 has higher estimated_pd but P2 has higher required FTE per month.
        # apply should use P1 recommendation (highest total FTE) to cover both phases.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=10),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 900.0), est("P2", 80.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        dev_role = new_project.team_by_name("Team").roles[0]
        # P1 needs 5 devs (ceil(891/200)=5); P2 needs 4 devs (ceil(79.2/20)=4).
        # P1 wins by total FTE — team should be sized for 5 devs.
        assert dev_role.count == 5

    def test_apply_returns_valid_project_input(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        # ProjectInput validates on construction — success means it's valid
        assert new_project.teams[0].name == "Team"
        assert new_project.estimates[0].effort_pd == 60.0

    def test_apply_preserves_capacity_adjustment_config_on_team(self):
        team_adj = CapacityAdjustmentConfig(lower_bound_pct=5.0, upper_bound_pct=20.0)
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
            team_capacity_adj=team_adj,
        )
        adjuster = CapacityAdjuster(make_config())
        summaries = adjuster.recommend_adjustments(project)
        new_project = adjuster.apply_adjustments(project, summaries)
        team = new_project.team_by_name("Team")
        assert team.capacity_adjustment is not None
        assert team.capacity_adjustment.lower_bound_pct == 5.0
