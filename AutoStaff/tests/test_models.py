"""Tests for all Pydantic models (team, timeline, estimate, allocation, config)."""
import pytest
from pydantic import ValidationError

from src.config import AppConfig
from src.models.team import Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.allocation import AllocationCell, AllocationGrid
from src.models.project import ProjectInput


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def valid_role() -> Role:
    return Role(name="Developer", max_fte=1.0, count=2)


@pytest.fixture
def valid_team(valid_role) -> Team:
    return Team(name="Backend", roles=[valid_role])


@pytest.fixture
def valid_timeline() -> Timeline:
    return Timeline(
        start="2026-04",
        phases=[
            Phase(name="Analysis", duration_months=2),
            Phase(name="Development", duration_months=3),
        ],
    )


@pytest.fixture
def valid_config() -> AppConfig:
    return AppConfig()


@pytest.fixture
def minimal_project(valid_config, valid_timeline, valid_team) -> ProjectInput:
    return ProjectInput(
        config=valid_config,
        timeline=valid_timeline,
        teams=[valid_team],
        estimates=[Estimate(team="Backend", phase="Analysis", effort_pd=40)],
    )


# ---------------------------------------------------------------------------
# AppConfig
# ---------------------------------------------------------------------------

class TestAppConfig:
    def test_defaults(self):
        cfg = AppConfig()
        assert cfg.working_days_per_month == 18.5
        assert cfg.effort_tolerance_pct == 10.0
        assert cfg.min_allocation == 0.1
        assert cfg.prefer_full_fte is True
        assert cfg.allow_parallel_phases is False

    def test_custom_values(self):
        cfg = AppConfig(working_days_per_month=20, effort_tolerance_pct=5, min_allocation=0.0)
        assert cfg.working_days_per_month == 20
        assert cfg.effort_tolerance_pct == 5

    def test_zero_working_days_rejected(self):
        with pytest.raises(ValidationError, match="working_days_per_month"):
            AppConfig(working_days_per_month=0)

    def test_negative_working_days_rejected(self):
        with pytest.raises(ValidationError):
            AppConfig(working_days_per_month=-1)

    def test_negative_tolerance_rejected(self):
        with pytest.raises(ValidationError):
            AppConfig(effort_tolerance_pct=-1)

    def test_min_allocation_at_zero_accepted(self):
        cfg = AppConfig(min_allocation=0.0)
        assert cfg.min_allocation == 0.0

    def test_min_allocation_at_one_rejected(self):
        with pytest.raises(ValidationError):
            AppConfig(min_allocation=1.0)


# ---------------------------------------------------------------------------
# Role
# ---------------------------------------------------------------------------

class TestRole:
    def test_valid_construction(self, valid_role):
        assert valid_role.name == "Developer"
        assert valid_role.max_fte == 1.0
        assert valid_role.count == 2

    def test_max_fte_boundary_values(self):
        # 1.0 is valid
        r = Role(name="X", max_fte=1.0, count=1)
        assert r.max_fte == 1.0
        # small positive is valid
        r2 = Role(name="X", max_fte=0.1, count=1)
        assert r2.max_fte == 0.1

    def test_zero_max_fte_rejected(self):
        with pytest.raises(ValidationError, match="max_fte"):
            Role(name="X", max_fte=0.0, count=1)

    def test_negative_max_fte_rejected(self):
        with pytest.raises(ValidationError):
            Role(name="X", max_fte=-0.5, count=1)

    def test_max_fte_above_one_rejected(self):
        with pytest.raises(ValidationError):
            Role(name="X", max_fte=1.1, count=1)

    def test_zero_count_rejected(self):
        with pytest.raises(ValidationError, match="count"):
            Role(name="X", max_fte=1.0, count=0)

    def test_negative_count_rejected(self):
        with pytest.raises(ValidationError):
            Role(name="X", max_fte=1.0, count=-1)


# ---------------------------------------------------------------------------
# Team
# ---------------------------------------------------------------------------

class TestTeam:
    def test_valid_construction(self, valid_team):
        assert valid_team.name == "Backend"
        assert len(valid_team.roles) == 1

    def test_multiple_roles(self):
        t = Team(
            name="Full Stack",
            roles=[
                Role(name="Lead", max_fte=0.8, count=1),
                Role(name="Dev", max_fte=1.0, count=3),
            ],
        )
        assert len(t.roles) == 2

    def test_empty_roles_rejected(self):
        with pytest.raises(ValidationError, match="role"):
            Team(name="Empty", roles=[])


# ---------------------------------------------------------------------------
# Phase & Timeline
# ---------------------------------------------------------------------------

class TestPhase:
    def test_valid_construction(self):
        p = Phase(name="Analysis", duration_months=2)
        assert p.name == "Analysis"
        assert p.duration_months == 2

    def test_zero_duration_rejected(self):
        with pytest.raises(ValidationError, match="duration_months"):
            Phase(name="X", duration_months=0)

    def test_negative_duration_rejected(self):
        with pytest.raises(ValidationError):
            Phase(name="X", duration_months=-1)

    def test_start_end_month_none_before_timeline(self):
        p = Phase(name="X", duration_months=1)
        assert p.start_month is None
        assert p.end_month is None


class TestTimeline:
    def test_phase_months_computed(self, valid_timeline):
        phases = valid_timeline.phases
        assert phases[0].start_month == "2026-04"
        assert phases[0].end_month == "2026-05"
        assert phases[1].start_month == "2026-06"
        assert phases[1].end_month == "2026-08"

    def test_single_month_phase(self):
        t = Timeline(start="2026-01", phases=[Phase(name="Deploy", duration_months=1)])
        assert t.phases[0].start_month == "2026-01"
        assert t.phases[0].end_month == "2026-01"

    def test_year_boundary_rollover(self):
        t = Timeline(
            start="2026-11",
            phases=[
                Phase(name="A", duration_months=2),   # Nov–Dec 2026
                Phase(name="B", duration_months=2),   # Jan–Feb 2027
            ],
        )
        assert t.phases[0].start_month == "2026-11"
        assert t.phases[0].end_month == "2026-12"
        assert t.phases[1].start_month == "2027-01"
        assert t.phases[1].end_month == "2027-02"

    def test_all_months_list(self, valid_timeline):
        months = valid_timeline.all_months
        assert months == [
            "2026-04", "2026-05",               # Analysis (2 months)
            "2026-06", "2026-07", "2026-08",    # Development (3 months)
        ]

    def test_phase_months_method(self, valid_timeline):
        assert valid_timeline.phases[0].months() == ["2026-04", "2026-05"]

    def test_invalid_start_format_rejected(self):
        with pytest.raises(ValidationError):
            Timeline(start="April-2026", phases=[Phase(name="X", duration_months=1)])

    def test_invalid_month_value_rejected(self):
        with pytest.raises(ValidationError):
            Timeline(start="2026-13", phases=[Phase(name="X", duration_months=1)])

    def test_empty_phases_rejected(self):
        with pytest.raises(ValidationError):
            Timeline(start="2026-01", phases=[])


# ---------------------------------------------------------------------------
# Estimate
# ---------------------------------------------------------------------------

class TestEstimate:
    def test_valid_construction(self):
        e = Estimate(team="Backend", phase="Analysis", effort_pd=40.0)
        assert e.effort_pd == 40.0

    def test_zero_effort_accepted(self):
        e = Estimate(team="Backend", phase="Analysis", effort_pd=0.0)
        assert e.effort_pd == 0.0

    def test_negative_effort_rejected(self):
        with pytest.raises(ValidationError, match="effort_pd"):
            Estimate(team="Backend", phase="Analysis", effort_pd=-1.0)

    def test_fractional_effort_accepted(self):
        e = Estimate(team="QA", phase="Testing", effort_pd=12.5)
        assert e.effort_pd == 12.5


# ---------------------------------------------------------------------------
# AllocationCell
# ---------------------------------------------------------------------------

class TestAllocationCell:
    def test_valid_construction(self):
        c = AllocationCell(role_name="Dev", month="2026-04", fte=0.8)
        assert c.fte == 0.8

    def test_fte_boundaries(self):
        AllocationCell(role_name="X", month="2026-01", fte=0.0)
        AllocationCell(role_name="X", month="2026-01", fte=1.0)

    def test_fte_above_one_rejected(self):
        with pytest.raises(ValidationError, match="fte"):
            AllocationCell(role_name="X", month="2026-01", fte=1.01)

    def test_fte_below_zero_rejected(self):
        with pytest.raises(ValidationError):
            AllocationCell(role_name="X", month="2026-01", fte=-0.1)

    def test_invalid_month_format_rejected(self):
        with pytest.raises(ValidationError, match="month"):
            AllocationCell(role_name="X", month="April-2026", fte=0.5)

    def test_invalid_month_value_rejected(self):
        with pytest.raises(ValidationError):
            AllocationCell(role_name="X", month="2026-00", fte=0.5)


# ---------------------------------------------------------------------------
# AllocationGrid
# ---------------------------------------------------------------------------

class TestAllocationGrid:
    def test_set_and_get(self):
        g = AllocationGrid()
        g.set("Dev", "2026-04", 1.0)
        assert g.get("Dev", "2026-04") == 1.0

    def test_get_missing_defaults_to_zero(self):
        g = AllocationGrid()
        assert g.get("Nobody", "2026-01") == 0.0

    def test_total_fte_for_month(self):
        g = AllocationGrid()
        g.set("Dev #1", "2026-04", 1.0)
        g.set("Dev #2", "2026-04", 0.5)
        assert g.total_fte_for_month("2026-04") == pytest.approx(1.5)

    def test_total_pd_for_role(self):
        g = AllocationGrid()
        g.set("Dev", "2026-04", 1.0)
        g.set("Dev", "2026-05", 0.5)
        # (1.0 + 0.5) × 20 WD = 30 PD
        assert g.total_pd_for_role("Dev", 20.0) == pytest.approx(30.0)

    def test_roles_list(self):
        g = AllocationGrid()
        g.set("Alice", "2026-04", 0.5)
        g.set("Bob", "2026-04", 1.0)
        assert set(g.roles()) == {"Alice", "Bob"}

    def test_value_rounded_to_4_decimals(self):
        g = AllocationGrid()
        g.set("Dev", "2026-04", 1 / 3)
        assert g.get("Dev", "2026-04") == pytest.approx(0.3333, abs=1e-4)


# ---------------------------------------------------------------------------
# ProjectInput cross-reference validation
# ---------------------------------------------------------------------------

class TestProjectInput:
    def test_valid_project(self, minimal_project):
        assert len(minimal_project.teams) == 1
        assert len(minimal_project.estimates) == 1

    def test_unknown_team_in_estimate_rejected(self, valid_config, valid_timeline, valid_team):
        with pytest.raises(ValidationError, match="unknown team"):
            ProjectInput(
                config=valid_config,
                timeline=valid_timeline,
                teams=[valid_team],
                estimates=[Estimate(team="NonExistent", phase="Analysis", effort_pd=10)],
            )

    def test_unknown_phase_in_estimate_rejected(self, valid_config, valid_timeline, valid_team):
        with pytest.raises(ValidationError, match="unknown phase"):
            ProjectInput(
                config=valid_config,
                timeline=valid_timeline,
                teams=[valid_team],
                estimates=[Estimate(team="Backend", phase="NoSuchPhase", effort_pd=10)],
            )

    def test_no_estimates_accepted(self, valid_config, valid_timeline, valid_team):
        p = ProjectInput(
            config=valid_config,
            timeline=valid_timeline,
            teams=[valid_team],
            estimates=[],
        )
        assert p.estimates == []

    def test_team_by_name(self, minimal_project):
        t = minimal_project.team_by_name("Backend")
        assert t.name == "Backend"

    def test_team_by_name_missing_raises(self, minimal_project):
        with pytest.raises(KeyError):
            minimal_project.team_by_name("Nobody")

    def test_phase_by_name(self, minimal_project):
        p = minimal_project.phase_by_name("Analysis")
        assert p.name == "Analysis"
