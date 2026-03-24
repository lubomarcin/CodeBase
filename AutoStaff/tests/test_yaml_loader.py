"""Tests for src/io/yaml_loader.py."""
import textwrap
from pathlib import Path

import pytest

from src.io.yaml_loader import load_project
from src.models.project import ProjectInput


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def write_yaml(tmp_path: Path, content: str) -> Path:
    """Write a YAML string to a temp file and return the path."""
    f = tmp_path / "project.yaml"
    f.write_text(textwrap.dedent(content), encoding="utf-8")
    return f


MINIMAL_YAML = """\
    config:
      working_days_per_month: 20
      effort_tolerance_pct: 10
      min_allocation: 0.1
      prefer_full_fte: true

    timeline:
      start: "2026-04"
      phases:
        - name: "Analysis"
          duration_months: 2
        - name: "Development"
          duration_months: 3

    teams:
      - name: "Backend"
        roles:
          - name: "Developer"
            max_fte: 1.0
            count: 2

    estimates:
      - team: "Backend"
        phase: "Analysis"
        effort_pd: 40
      - team: "Backend"
        phase: "Development"
        effort_pd: 200
"""


# ---------------------------------------------------------------------------
# Happy-path tests
# ---------------------------------------------------------------------------

class TestLoadProjectSuccess:
    def test_loads_minimal_yaml(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        assert isinstance(project, ProjectInput)

    def test_loads_sample_project_yaml(self):
        """Integration test against the real sample file."""
        project = load_project("data/sample_project.yaml")
        assert len(project.teams) == 3
        assert [t.name for t in project.teams] == ["Backend", "Frontend", "QA"]
        assert len(project.timeline.phases) == 4
        assert len(project.estimates) == 12

    def test_config_values_loaded(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        assert project.config.working_days_per_month == 20
        assert project.config.effort_tolerance_pct == 10

    def test_phase_dates_computed(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        phases = project.timeline.phases
        assert phases[0].start_month == "2026-04"
        assert phases[0].end_month == "2026-05"
        assert phases[1].start_month == "2026-06"
        assert phases[1].end_month == "2026-08"

    def test_all_months_span(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        assert project.timeline.all_months == [
            "2026-04", "2026-05",
            "2026-06", "2026-07", "2026-08",
        ]

    def test_role_attributes_loaded(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        role = project.teams[0].roles[0]
        assert role.name == "Developer"
        assert role.max_fte == 1.0
        assert role.count == 2

    def test_estimates_cross_references_valid(self, tmp_path):
        path = write_yaml(tmp_path, MINIMAL_YAML)
        project = load_project(path)
        assert project.estimates[0].team == "Backend"
        assert project.estimates[0].phase == "Analysis"
        assert project.estimates[0].effort_pd == 40

    def test_missing_estimates_section_yields_empty_list(self, tmp_path):
        yaml_no_estimates = """\
            config:
              working_days_per_month: 20
            timeline:
              start: "2026-04"
              phases:
                - name: "Analysis"
                  duration_months: 1
            teams:
              - name: "Backend"
                roles:
                  - name: "Dev"
                    max_fte: 1.0
                    count: 1
        """
        path = write_yaml(tmp_path, yaml_no_estimates)
        project = load_project(path)
        assert project.estimates == []

    def test_default_config_used_when_section_absent(self, tmp_path):
        yaml_no_config = """\
            timeline:
              start: "2026-01"
              phases:
                - name: "Phase1"
                  duration_months: 1
            teams:
              - name: "T"
                roles:
                  - name: "R"
                    max_fte: 1.0
                    count: 1
        """
        path = write_yaml(tmp_path, yaml_no_config)
        project = load_project(path)
        assert project.config.working_days_per_month == 18.5  # default


# ---------------------------------------------------------------------------
# File / YAML structure errors
# ---------------------------------------------------------------------------

class TestLoadProjectFileErrors:
    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_project(tmp_path / "nonexistent.yaml")

    def test_invalid_yaml_syntax(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("key: [unclosed bracket", encoding="utf-8")
        with pytest.raises(ValueError, match="parse YAML"):
            load_project(bad)

    def test_non_mapping_top_level(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("- item1\n- item2\n", encoding="utf-8")
        with pytest.raises(ValueError, match="mapping"):
            load_project(bad)


# ---------------------------------------------------------------------------
# Missing required sections
# ---------------------------------------------------------------------------

class TestLoadProjectMissingSections:
    def test_missing_timeline_raises(self, tmp_path):
        yaml = """\
            teams:
              - name: "T"
                roles:
                  - name: "R"
                    max_fte: 1.0
                    count: 1
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError, match="timeline"):
            load_project(path)

    def test_missing_teams_raises(self, tmp_path):
        yaml = """\
            timeline:
              start: "2026-01"
              phases:
                - name: "P"
                  duration_months: 1
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError, match="teams"):
            load_project(path)

    def test_missing_timeline_start_raises(self, tmp_path):
        yaml = """\
            timeline:
              phases:
                - name: "P"
                  duration_months: 1
            teams:
              - name: "T"
                roles:
                  - name: "R"
                    max_fte: 1.0
                    count: 1
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError, match="start"):
            load_project(path)


# ---------------------------------------------------------------------------
# Invalid cross-references in estimates
# ---------------------------------------------------------------------------

class TestLoadProjectInvalidReferences:
    def _yaml_with_estimate(self, team: str, phase: str) -> str:
        return f"""\
            timeline:
              start: "2026-04"
              phases:
                - name: "Analysis"
                  duration_months: 2
            teams:
              - name: "Backend"
                roles:
                  - name: "Dev"
                    max_fte: 1.0
                    count: 1
            estimates:
              - team: "{team}"
                phase: "{phase}"
                effort_pd: 10
        """

    def test_unknown_team_in_estimate(self, tmp_path):
        path = write_yaml(tmp_path, self._yaml_with_estimate("NoTeam", "Analysis"))
        with pytest.raises(ValueError, match="unknown team"):
            load_project(path)

    def test_unknown_phase_in_estimate(self, tmp_path):
        path = write_yaml(tmp_path, self._yaml_with_estimate("Backend", "NoPhase"))
        with pytest.raises(ValueError, match="unknown phase"):
            load_project(path)


# ---------------------------------------------------------------------------
# Invalid field values (caught by Pydantic)
# ---------------------------------------------------------------------------

class TestLoadProjectInvalidValues:
    def test_negative_effort_pd(self, tmp_path):
        yaml = """\
            timeline:
              start: "2026-04"
              phases:
                - name: "Analysis"
                  duration_months: 1
            teams:
              - name: "Backend"
                roles:
                  - name: "Dev"
                    max_fte: 1.0
                    count: 1
            estimates:
              - team: "Backend"
                phase: "Analysis"
                effort_pd: -10
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError):
            load_project(path)

    def test_invalid_max_fte(self, tmp_path):
        yaml = """\
            timeline:
              start: "2026-04"
              phases:
                - name: "P"
                  duration_months: 1
            teams:
              - name: "Backend"
                roles:
                  - name: "Dev"
                    max_fte: 1.5
                    count: 1
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError):
            load_project(path)

    def test_zero_duration_phase(self, tmp_path):
        yaml = """\
            timeline:
              start: "2026-04"
              phases:
                - name: "P"
                  duration_months: 0
            teams:
              - name: "T"
                roles:
                  - name: "R"
                    max_fte: 1.0
                    count: 1
        """
        path = write_yaml(tmp_path, yaml)
        with pytest.raises(ValueError):
            load_project(path)

    def test_sample_project_year_boundary(self):
        """Verify Nov→Jan rollover in the real sample file."""
        project = load_project("data/sample_project.yaml")
        phases = {p.name: p for p in project.timeline.phases}
        assert phases["Testing"].start_month == "2026-11"
        assert phases["Testing"].end_month == "2027-01"
        assert phases["Deployment"].start_month == "2027-02"
        assert phases["Deployment"].end_month == "2027-02"
