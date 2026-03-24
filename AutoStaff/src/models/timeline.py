"""Phase and Timeline Pydantic models."""
from pydantic import BaseModel, field_validator, model_validator


def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    """Advance (year, month) by n months."""
    month += n
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    return year, month


def _fmt(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


class Phase(BaseModel):
    """A named project phase with a fixed duration in months.

    start_month and end_month are set by the Timeline model_validator
    after the full phases list is known.
    """

    name: str
    duration_months: int
    start_month: str | None = None  # "YYYY-MM", populated by Timeline validator
    end_month: str | None = None    # "YYYY-MM", inclusive last month

    @field_validator("duration_months")
    @classmethod
    def positive_duration(cls, v: int) -> int:
        if v < 1:
            raise ValueError("duration_months must be >= 1")
        return v

    def months(self) -> list[str]:
        """Return all month labels (YYYY-MM) covered by this phase.

        Requires start_month/end_month to be set (call after Timeline is built).
        """
        if self.start_month is None:
            raise RuntimeError("Phase.start_month has not been set — build via Timeline first")
        year, month = map(int, self.start_month.split("-"))
        result: list[str] = []
        for _ in range(self.duration_months):
            result.append(_fmt(year, month))
            year, month = _add_months(year, month, 1)
        return result


class Timeline(BaseModel):
    """Project timeline: a start month and an ordered list of sequential phases."""

    start: str           # "YYYY-MM"
    phases: list[Phase]

    @field_validator("start")
    @classmethod
    def valid_start_format(cls, v: str) -> str:
        parts = v.split("-")
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise ValueError("start must be in YYYY-MM format")
        year, month = int(parts[0]), int(parts[1])
        if not (1 <= month <= 12):
            raise ValueError("start month must be between 01 and 12")
        return v

    @field_validator("phases")
    @classmethod
    def at_least_one_phase(cls, v: list[Phase]) -> list[Phase]:
        if not v:
            raise ValueError("Timeline must have at least one phase")
        return v

    @model_validator(mode="after")
    def compute_phase_months(self) -> "Timeline":
        """Fill start_month and end_month for each phase sequentially."""
        year, month = map(int, self.start.split("-"))
        for phase in self.phases:
            phase.start_month = _fmt(year, month)
            end_year, end_month = _add_months(year, month, phase.duration_months - 1)
            phase.end_month = _fmt(end_year, end_month)
            year, month = _add_months(year, month, phase.duration_months)
        return self

    @property
    def all_months(self) -> list[str]:
        """All month labels across the entire timeline, in order."""
        months: list[str] = []
        for phase in self.phases:
            months.extend(phase.months())
        return months
