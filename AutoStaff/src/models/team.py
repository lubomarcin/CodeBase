"""Team and Role Pydantic models."""
from pydantic import BaseModel, field_validator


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

    @field_validator("roles")
    @classmethod
    def at_least_one_role(cls, v: list[Role]) -> list[Role]:
        if not v:
            raise ValueError("A team must have at least one role")
        return v
