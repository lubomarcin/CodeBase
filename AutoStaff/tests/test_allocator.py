"""Tests for src/engine/allocator.py.

Covers: exact fit, over-capacity (under-allocated), under-capacity (over-allocated),
single role, multi-role, multi-phase, fractional remainders, prefer_full_fte=False.
"""
import pytest

from src.config import AppConfig
from src.engine.allocator import allocate, _person_names
from src.models.team import Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.project import ProjectInput


# ---------------------------------------------------------------------------
# Shared fixture helpers
# ---------------------------------------------------------------------------

WD = 20.0  # working days per month — keeps maths simple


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


# ---------------------------------------------------------------------------
# _person_names helper
# ---------------------------------------------------------------------------

class TestPersonNames:
    def test_single_count_uses_bare_name(self):
        role = Role(name="Lead", max_fte=0.8, count=1)
        assert _person_names(role) == ["Lead"]

    def test_multi_count_uses_numbered_names(self):
        role = Role(name="Developer", max_fte=1.0, count=3)
        assert _person_names(role) == ["Developer #1", "Developer #2", "Developer #3"]


# ---------------------------------------------------------------------------
# Exact fit
# ---------------------------------------------------------------------------

class TestExactFit:
    """Effort exactly equals total capacity → grid fills perfectly, no warnings."""

    def test_single_role_single_month_exact(self):
        # 1 role, 1 month, 20 WD → effort=20 PD fills the month at 1.0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert warnings == []

    def test_single_role_two_months_exact(self):
        # 1 role, 2 months, effort=40 PD → both months at 1.0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)
        assert warnings == []

    def test_max_fte_less_than_one_exact(self):
        # max_fte=0.5, 2 months → capacity = 2×0.5×20 = 20 PD; effort=20 PD
        project = make_project(
            roles=[Role(name="TL", max_fte=0.5, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("TL", "2026-01") == pytest.approx(0.5)
        assert grid.get("TL", "2026-02") == pytest.approx(0.5)
        assert warnings == []


# ---------------------------------------------------------------------------
# Over-capacity (estimate > team capacity → under-allocated)
# ---------------------------------------------------------------------------

class TestOverCapacity:
    """Effort exceeds what the team can provide — all months maxed, tolerance warning."""

    def test_single_role_over_capacity_maxes_out(self):
        # capacity=40 PD (2 months), effort=80 PD → both months at 1.0, 50% under
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 80.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)
        assert any("under" in w for w in warnings)

    def test_over_capacity_warning_mentions_team_and_phase(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="Analysis", duration_months=1)],
            estimates=[est("Analysis", 100.0, team="Backend")],
            team_name="Backend",
        )
        _, warnings = allocate(project)
        assert any("Backend/Analysis" in w for w in warnings)

    def test_multi_role_over_capacity_all_maxed(self):
        # 1 Lead (0.8) + 2 Devs (1.0×2) over 1 month → cap = (0.8+2)×20 = 56 PD
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.8, count=1),
                Role(name="Dev", max_fte=1.0, count=2),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 200.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Lead", "2026-01") == pytest.approx(0.8)
        assert grid.get("Dev #1", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-01") == pytest.approx(1.0)
        assert any("under" in w for w in warnings)


# ---------------------------------------------------------------------------
# Under-capacity (estimate well within capacity → partial allocation, no warning)
# ---------------------------------------------------------------------------

class TestUnderCapacity:
    """Effort well within capacity — roles are partially used, within tolerance."""

    def test_single_role_half_capacity(self):
        # 2 months capacity=40 PD, effort=20 PD → 1 full month + 0 remainder
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],
        )
        grid, warnings = allocate(project)
        allocated = grid.get("Dev", "2026-01") + grid.get("Dev", "2026-02")
        assert allocated == pytest.approx(1.0)   # 1 FTE across 2 months
        assert warnings == []

    def test_fractional_remainder_placed_in_first_month(self):
        # effort=30 PD in first phase (2 months) → right-aligned ramp-up:
        # 0.5 FTE in month 1 (fractional start), 1.0 FTE in month 2 (full peak).
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 30.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.5)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)
        assert warnings == []

    def test_sub_threshold_remainder_absorbed_into_last_full_month(self):
        # effort=21 PD in first phase (2 months, right-aligned):
        # → 1 full month (20 PD) placed at month 2; 1 PD remainder = 0.05 FTE < threshold
        # → absorbed into the full month at month 2: 1.0 + 0.05 = 1.05 FTE; month 1 stays 0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 21.0)],
            min_allocation=0.1,
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.05)
        # Coverage: 21 PD allocated vs 21 estimated (no tolerance warning)
        assert not any("Team/P1" in w for w in warnings)
        # 1.05 > max_fte=1.0 is expected and intentional — absorption trades a tiny
        # max_fte exceedance for full estimate coverage
        assert any("exceeds" in w for w in warnings)


# ---------------------------------------------------------------------------
# Coverage guarantee: allocated >= estimate × 0.99
# ---------------------------------------------------------------------------

class TestCoverageGuarantee:
    """Allocated PD must never fall more than 1% below the estimate."""

    FLOOR = 0.99  # must achieve at least 99% of target

    def _assert_covered(self, grid, project):
        """Helper: check each (team, phase) estimate is covered up to available capacity.

        When estimate > capacity, all months are at max_fte (best effort).
        When estimate <= capacity, allocated must be >= 99% of estimate.
        """
        for e in project.estimates:
            team = project.team_by_name(e.team)
            phase = project.phase_by_name(e.phase)
            months = phase.months()
            wd = project.config.working_days_per_month
            allocated = sum(
                grid.get(name, m) * wd
                for role in team.roles
                for name in _person_names(role)
                for m in months
            )
            # Maximum achievable = all persons at max_fte for all phase months
            capacity = sum(
                role.count * role.max_fte * len(months) * wd
                for role in team.roles
            )
            target = min(e.effort_pd, capacity)
            assert allocated >= target * self.FLOOR - 1e-6, (
                f"{e.team}/{e.phase}: allocated {allocated:.2f} PD < "
                f"99% of achievable {target:.2f} PD "
                f"(estimate {e.effort_pd:.2f}, capacity {capacity:.2f})"
            )

    def test_exact_fit_covered(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        grid, _ = allocate(project)
        self._assert_covered(grid, project)

    def test_remainder_below_min_allocation_still_covered(self):
        # 21 PD → remainder 1 PD = 0.05 FTE < 0.1 min → absorbed, still 100% covered
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 21.0)],
            min_allocation=0.1,
        )
        grid, _ = allocate(project)
        self._assert_covered(grid, project)

    def test_very_small_effort_covered(self):
        # 0.5 PD effort — rem_fte=0.025 < min_allocation → bumped to min_allocation
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 0.5)],
            min_allocation=0.1,
        )
        grid, _ = allocate(project)
        self._assert_covered(grid, project)

    def test_multi_role_proportional_split_covered(self):
        # Proportional split across Lead + 2 Devs; each person's share may be non-integer
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.8, count=1),
                Role(name="Dev", max_fte=1.0, count=2),
            ],
            phases=[Phase(name="P1", duration_months=3)],
            estimates=[est("P1", 97.0)],  # awkward number → remainders
        )
        grid, _ = allocate(project)
        self._assert_covered(grid, project)

    def test_multi_phase_each_phase_covered(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
                Phase(name="P3", duration_months=1),
            ],
            estimates=[est("P1", 13.0), est("P2", 7.0), est("P3", 19.0)],
            min_allocation=0.1,
        )
        grid, _ = allocate(project)
        self._assert_covered(grid, project)

    def test_sample_project_all_estimates_covered(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        self._assert_covered(grid, project)


# ---------------------------------------------------------------------------
# Multi-role distribution
# ---------------------------------------------------------------------------

class TestMultiRole:
    """Effort is distributed proportionally by count × max_fte."""

    def test_sequential_packing_first_person_filled_before_second(self):
        # 2 Devs with max_fte=1.0, effort=40 PD over 2 months (capacity=40 PD per person)
        # Sequential packing: Dev #1 absorbs all 40 PD (2 full months), Dev #2 gets 0
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        grid, warnings = allocate(project)
        # Dev #1 fills both months at full capacity
        assert grid.get("Dev #1", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-02") == pytest.approx(1.0)
        # Dev #2 is not needed — effort fits in one person
        assert grid.get("Dev #2", "2026-01") == pytest.approx(0.0)
        assert grid.get("Dev #2", "2026-02") == pytest.approx(0.0)
        assert warnings == []

    def test_proportional_split_by_max_fte(self):
        # Lead (0.5) + Dev (1.0), effort=30 PD
        # weights: Lead=0.5, Dev=1.0 → total=1.5
        # Lead share = 30 × 0.5/1.5 = 10 PD → 10/20=0.5 FTE
        # Dev share  = 30 × 1.0/1.5 = 20 PD → 20/20=1.0 FTE
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=0.5, count=1),
                Role(name="Dev", max_fte=1.0, count=1),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 30.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Lead", "2026-01") == pytest.approx(0.5)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert warnings == []

    def test_count_affects_weight(self):
        # 1 Lead (max_fte=1.0, count=1) + Dev (max_fte=1.0, count=2)
        # weights: Lead=1×1.0=1, Dev=2×1.0=2 → total=3
        # effort=60 PD → Lead gets 20 PD, each Dev gets 20 PD
        project = make_project(
            roles=[
                Role(name="Lead", max_fte=1.0, count=1),
                Role(name="Dev", max_fte=1.0, count=2),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 60.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Lead", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-01") == pytest.approx(1.0)
        assert warnings == []

    def test_grid_contains_all_roles_even_for_zero_allocation(self):
        # Team has 2 roles but only one phase in the timeline
        project = make_project(
            roles=[
                Role(name="Dev", max_fte=1.0, count=1),
                Role(name="QA", max_fte=1.0, count=1),
            ],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 20.0)],  # only one estimate (no QA estimate)
        )
        grid, _ = allocate(project)
        # Both should appear in the grid (pre-populated at 0)
        assert "Dev" in grid.roles()
        assert "QA" in grid.roles()

    def test_n_minus_1_full_fte_plus_one_fractional_non_first_phase(self):
        # 3 people, max_fte=1.0, non-first phase P2 (3 months), effort=150 PD.
        # person_capacity = 1.0 × 3 × 20 = 60 PD.
        # Person #1: 60 PD → 1.0 all 3 months.
        # Person #2: 60 PD → 1.0 all 3 months.
        # Person #3: 30 PD → 1 full month then taper (0.25 FTE) for remaining 2 months.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=3)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=3),
            ],
            estimates=[est("P2", 150.0)],
            min_allocation=0.0,
        )
        grid, _ = allocate(project)
        # P2 months: 2026-02, 2026-03, 2026-04
        assert grid.get("Dev #1", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-03") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-04") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-03") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-04") == pytest.approx(1.0)
        # Person #3 gets 30 PD: 1 full month at start, taper for the rest
        assert grid.get("Dev #3", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev #3", "2026-03") == pytest.approx(0.25)
        assert grid.get("Dev #3", "2026-04") == pytest.approx(0.25)

    def test_fractional_person_taper_at_end_for_non_first_phase(self):
        # 2 people, max_fte=1.0, non-first phase P2 (2 months), effort=70 PD.
        # person_capacity = 40 PD.
        # Person #1: 40 PD → 1.0 both months.
        # Person #2: 30 PD → full first month (2026-02), taper at end (2026-03 = 0.5).
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=2),
            ],
            estimates=[est("P2", 70.0)],
            min_allocation=0.0,
        )
        grid, _ = allocate(project)
        assert grid.get("Dev #1", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-03") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-02") == pytest.approx(1.0)   # full at start
        assert grid.get("Dev #2", "2026-03") == pytest.approx(0.5)   # taper at end

    def test_fractional_person_taper_at_start_for_first_phase(self):
        # 2 people, max_fte=1.0, FIRST phase P1 (2 months, reversed), effort=70 PD.
        # person_capacity = 40 PD.
        # Person #1: 40 PD → 1.0 both months (reversed order fills latest months first,
        #            so both months get 1.0 regardless of direction).
        # Person #2: 30 PD with reversed months [2026-02, 2026-01]:
        #   - n_full=1 → 2026-02 (reversed month[0]) gets 1.0.
        #   - Remaining 10 PD spread as taper over 2026-01 (0.5 FTE).
        # Natural order: 2026-01 = 0.5 (taper at start), 2026-02 = 1.0 (full at end).
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 70.0)],
            min_allocation=0.0,
        )
        grid, _ = allocate(project)
        assert grid.get("Dev #1", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev #1", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev #2", "2026-01") == pytest.approx(0.5)   # taper at start
        assert grid.get("Dev #2", "2026-02") == pytest.approx(1.0)   # full at end


# ---------------------------------------------------------------------------
# Multi-phase
# ---------------------------------------------------------------------------

class TestMultiPhase:
    """Multiple phases with separate estimates, allocated independently."""

    def test_two_phases_separate_months(self):
        # Phase 1: Jan (20 PD), Phase 2: Feb (20 PD)
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0), est("P2", 20.0)],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)
        assert warnings == []

    def test_phase_with_no_estimate_stays_zero(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0)],  # no estimate for P2
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(0.0)

    def test_four_phases_correct_month_boundaries(self):
        # Mirrors the sample project structure at a small scale
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="Analysis", duration_months=1),    # 2026-01
                Phase(name="Development", duration_months=2), # 2026-02, 2026-03
                Phase(name="Testing", duration_months=1),     # 2026-04
            ],
            estimates=[
                est("Analysis", 20.0),     # 1 full month
                est("Development", 40.0),  # 2 full months
                est("Testing", 10.0),      # 0.5 FTE in Apr
            ],
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)   # Analysis
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)   # Development
        assert grid.get("Dev", "2026-03") == pytest.approx(1.0)   # Development
        assert grid.get("Dev", "2026-04") == pytest.approx(0.5)   # Testing
        assert warnings == []

    def test_independent_tolerance_per_phase(self):
        # Phase 1 within tolerance, Phase 2 over-capacity
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[
                est("P1", 20.0),   # exact fit
                est("P2", 100.0),  # way over capacity (20 PD max)
            ],
        )
        _, warnings = allocate(project)
        phase_warnings = [w for w in warnings if "P2" in w]
        assert len(phase_warnings) >= 1


# ---------------------------------------------------------------------------
# Continuous allocation (start full, taper down)
# ---------------------------------------------------------------------------

class TestContinuousAllocation:
    """The first phase is right-aligned (ramp-up): effort is packed into the
    latest months first, so FTE builds from 0 toward max_fte by phase end.
    All other phases are left-aligned (ramp-down): full FTE at the start,
    tapering down toward the end."""

    def test_partial_first_phase_peaks_at_end(self):
        # First phase P1 (2 months), effort=20 PD (1 full month).
        # Right-aligned: month 1 stays 0, month 2 reaches full FTE.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=2),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 20.0), est("P2", 20.0)],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.0)   # P1 start — ramping up
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)   # P1 end — full peak
        assert grid.get("Dev", "2026-03") == pytest.approx(1.0)   # P2 start — full

    def test_fully_allocated_phase_all_months_at_max_fte(self):
        # P1 fills all 3 months. P2 fills all 3. No zeros anywhere.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=3),
                Phase(name="P2", duration_months=3),
            ],
            estimates=[est("P1", 60.0), est("P2", 60.0)],
        )
        grid, _ = allocate(project)
        for m in ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]:
            assert grid.get("Dev", m) == pytest.approx(1.0)

    def test_fractional_first_phase_ramps_up(self):
        # P1 (first phase): 3 months, effort=30 PD → right-aligned ramp-up.
        # 1 full month (20 PD) at the end + taper 10/(2×20)=0.25 in the two earlier months.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=3),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 30.0), est("P2", 20.0)],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.25)  # P1 ramp start
        assert grid.get("Dev", "2026-02") == pytest.approx(0.25)  # P1 ramp mid
        assert grid.get("Dev", "2026-03") == pytest.approx(1.0)   # P1 full peak at end
        assert grid.get("Dev", "2026-04") == pytest.approx(1.0)   # P2 full start (ramp-down)

    def test_taper_down_applies_to_any_phase_position(self):
        # The taper-down pattern applies regardless of whether the phase is first,
        # middle, or last.  Effort=30 PD in a 3-month last phase tapers down too.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=1),
                Phase(name="P2", duration_months=3),
            ],
            estimates=[est("P1", 20.0), est("P2", 30.0)],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)   # P1
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)   # P2 full start
        assert grid.get("Dev", "2026-03") == pytest.approx(0.25)  # taper
        assert grid.get("Dev", "2026-04") == pytest.approx(0.25)  # taper

    def test_single_phase_peaks_at_end(self):
        # Single phase (= first phase), effort=20 PD in 2 months → right-aligned:
        # month 1 stays 0, month 2 (the peak) reaches full FTE.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 20.0)],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)

    def test_fully_allocated_phase_alignment_is_irrelevant(self):
        # When all months are filled at max_fte there is no taper — all months 1.0.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=2),
                Phase(name="P2", duration_months=1),
            ],
            estimates=[est("P1", 40.0), est("P2", 20.0)],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)
        assert grid.get("Dev", "2026-03") == pytest.approx(1.0)

    def test_four_phases_taper_down_each_phase(self):
        # Each of 4 phases has 1 full month + remainder; all taper down.
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="Analysis", duration_months=1),    # 2026-01
                Phase(name="Development", duration_months=2), # 2026-02, 2026-03
                Phase(name="Testing", duration_months=1),     # 2026-04
            ],
            estimates=[
                est("Analysis", 20.0),     # 1 full month
                est("Development", 40.0),  # 2 full months
                est("Testing", 10.0),      # 0.5 FTE in Apr
            ],
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(1.0)   # Analysis
        assert grid.get("Dev", "2026-02") == pytest.approx(1.0)   # Development
        assert grid.get("Dev", "2026-03") == pytest.approx(1.0)   # Development
        assert grid.get("Dev", "2026-04") == pytest.approx(0.5)   # Testing


# ---------------------------------------------------------------------------
# prefer_full_fte = False (even distribution)
# ---------------------------------------------------------------------------

class TestEvenDistribution:
    def test_evenly_distributes_across_months(self):
        # effort=30 PD, 3 months → 30/(3×20)=0.5 FTE per month
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=3)],
            estimates=[est("P1", 30.0)],
            prefer_full_fte=False,
        )
        grid, warnings = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.5)
        assert grid.get("Dev", "2026-02") == pytest.approx(0.5)
        assert grid.get("Dev", "2026-03") == pytest.approx(0.5)

    def test_even_distribution_capped_at_max_fte(self):
        # effort exceeds capacity → capped at max_fte
        project = make_project(
            roles=[Role(name="Dev", max_fte=0.5, count=1)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 100.0)],
            prefer_full_fte=False,
        )
        grid, _ = allocate(project)
        assert grid.get("Dev", "2026-01") == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# Grid completeness & total PD helpers
# ---------------------------------------------------------------------------

class TestGridCompleteness:
    def test_all_project_months_present_for_all_roles(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[
                Phase(name="P1", duration_months=2),
                Phase(name="P2", duration_months=2),
            ],
            estimates=[est("P1", 20.0)],
        )
        grid, _ = allocate(project)
        # All 4 months should be in the grid even though P2 has no estimate
        months = grid.months_for("Dev")
        assert "2026-01" in months
        assert "2026-02" in months
        assert "2026-03" in months
        assert "2026-04" in months

    def test_total_pd_calculation(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=1)],
            phases=[Phase(name="P1", duration_months=2)],
            estimates=[est("P1", 40.0)],
        )
        grid, _ = allocate(project)
        total = grid.total_pd_for_role("Dev", WD)
        assert total == pytest.approx(40.0)

    def test_total_fte_for_month(self):
        project = make_project(
            roles=[Role(name="Dev", max_fte=1.0, count=2)],
            phases=[Phase(name="P1", duration_months=1)],
            estimates=[est("P1", 40.0)],
        )
        grid, _ = allocate(project)
        assert grid.total_fte_for_month("2026-01") == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# Integration: sample_project.yaml
# ---------------------------------------------------------------------------

class TestSampleProjectIntegration:
    def test_allocate_sample_project_produces_grid(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, warnings = allocate(project)
        # Grid should have rows for all named persons
        assert len(grid.roles()) > 0
        # All project months should appear
        for month in project.timeline.all_months:
            assert month in grid.months_for(grid.roles()[0])

    def test_sample_project_grid_has_no_large_fte_exceedances(self):
        # Absorption of sub-threshold remainders may push a month slightly above
        # max_fte (by at most min_allocation = 0.1).  Truly large values are bugs.
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        min_alloc = project.config.min_allocation
        for role_name in grid.roles():
            for month in grid.months_for(role_name):
                assert grid.get(role_name, month) <= 1.0 + min_alloc + 1e-6

    def test_sample_project_roles_named_correctly(self):
        from src.io.yaml_loader import load_project
        project = load_project("data/sample_project.yaml")
        grid, _ = allocate(project)
        role_names = grid.roles()
        # count=2 roles get numbered
        assert "Backend Developer #1" in role_names
        assert "Backend Developer #2" in role_names
        # count=1 roles use bare name
        assert "Backend Lead" in role_names
