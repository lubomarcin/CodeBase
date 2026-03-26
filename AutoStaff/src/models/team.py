"""Team and Role Pydantic models."""
from pydantic import BaseModel, field_validator


class CapacityAdjustmentConfig(BaseModel):
    """Per-team bounds for capacity adjustment recommendations.

    Overrides the global defaults from AppConfig when set on a Team.
    lower_bound_pct: how many % below the estimate the capacity may be
    upper_bound_pct: how many % above the estimate the capacity may be
    """

    lower_bound_pct: float = 1.0
    upper_bound_pct: float = 10.0

    @field_validator("lower_bound_pct", "upper_bound_pct")
    @classmethod
    def non_negative_bound(cls, v: float) -> float:
        if not (0.0 <= v <= 100.0):
            raise ValueError("bound must be in [0.0, 100.0]")
        return v


class Role(BaseModel):
    """A named position within a team, with capacity constraints."""

    name: str
    max_fte: float = 1.0   # Maximum FTE allocation per month (0.0–1.0)
    count: int = 1         # Number of people filling this role

    @field_validator("max_fte")
    @classmethod
    def valid_max_fte(cls, v: float) -> float:
        if not (0.0 < v <= 1.0):
            raise ValueError("max_fte must be in (0.0, 1.0]")
        return v

    @field_validator("count")
    @classmethod
    def positive_count(cls, v: int) -> int:
        if v < 1:
            raise ValueError("count must be >= 1")
        return v


class Team(BaseModel):
    """A named group of roles that share effort estimates per phase."""

    name: str
    roles: list[Role]
    capacity_adjustment: CapacityAdjustmentConfig | None = None

    @field_validator("roles")
    @classmethod
    def at_least_one_role(cls, v: list[Role]) -> list[Role]:
        if not v:
            raise ValueError("A team must have at least one role")
        return v
