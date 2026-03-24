"""Estimate Pydantic model."""
from pydantic import BaseModel, field_validator


class Estimate(BaseModel):
    """Effort estimate (in person-days) for a team during a specific phase."""

    team: str    # Must match a Team.name in the project
    phase: str   # Must match a Phase.name in the timeline
    effort_pd: float  # Total person-days for this team/phase combination

    @field_validator("effort_pd")
    @classmethod
    def non_negative_effort(cls, v: float) -> float:
        if v < 0:
            raise ValueError("effort_pd must be >= 0")
        return v
