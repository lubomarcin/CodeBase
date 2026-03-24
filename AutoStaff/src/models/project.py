"""ProjectInput — top-level model holding all validated project data."""
from pydantic import BaseModel, model_validator

from src.config import AppConfig
from src.models.team import Team
from src.models.timeline import Timeline
from src.models.estimate import Estimate


class ProjectInput(BaseModel):
    """Fully validated project definition, ready for the allocation engine."""

    config: AppConfig
    timeline: Timeline
    teams: list[Team]
    estimates: list[Estimate]

    @model_validator(mode="after")
    def validate_references(self) -> "ProjectInput":
        team_names = {t.name for t in self.teams}
        phase_names = {p.name for p in self.timeline.phases}

        for est in self.estimates:
            if est.team not in team_names:
                raise ValueError(
                    f"Estimate references unknown team '{est.team}'. "
                    f"Known teams: {sorted(team_names)}"
                )
            if est.phase not in phase_names:
                raise ValueError(
                    f"Estimate references unknown phase '{est.phase}'. "
                    f"Known phases: {sorted(phase_names)}"
                )
        return self

    def team_by_name(self, name: str) -> Team:
        for t in self.teams:
            if t.name == name:
                return t
        raise KeyError(f"No team named '{name}'")

    def phase_by_name(self, name: str):
        for p in self.timeline.phases:
            if p.name == name:
                return p
        raise KeyError(f"No phase named '{name}'")
