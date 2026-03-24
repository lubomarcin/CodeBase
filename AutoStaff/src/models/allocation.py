"""AllocationCell and AllocationGrid models."""
from pydantic import BaseModel, field_validator

# Per-role monthly allocation: {month_label: fte_value}
MonthAlloc = dict[str, float]


class AllocationCell(BaseModel):
    """A single FTE value for one role in one month."""

    role_name: str
    month: str   # "YYYY-MM"
    fte: float   # 0.0–1.0

    @field_validator("fte")
    @classmethod
    def valid_fte(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError("fte must be in [0.0, 1.0]")
        return v

    @field_validator("month")
    @classmethod
    def valid_month_format(cls, v: str) -> str:
        parts = v.split("-")
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise ValueError("month must be in YYYY-MM format")
        if not (1 <= int(parts[1]) <= 12):
            raise ValueError("month value must be between 01 and 12")
        return v


# Canonical grid type: {role_name: {month_label: fte_value}}
# e.g. {"Backend Developer #1": {"2026-04": 1.0, "2026-05": 0.5}}
GridData = dict[str, dict[str, float]]


class AllocationGrid(BaseModel):
    """The full staffing allocation across all roles and months."""

    grid: GridData = {}

    def set(self, role_name: str, month: str, fte: float) -> None:
        """Set the FTE for a role/month, initialising the inner dict if needed."""
        if role_name not in self.grid:
            self.grid[role_name] = {}
        self.grid[role_name][month] = round(fte, 4)

    def get(self, role_name: str, month: str) -> float:
        """Return the FTE for a role/month, defaulting to 0.0."""
        return self.grid.get(role_name, {}).get(month, 0.0)

    def roles(self) -> list[str]:
        return list(self.grid.keys())

    def months_for(self, role_name: str) -> list[str]:
        return list(self.grid.get(role_name, {}).keys())

    def total_fte_for_month(self, month: str) -> float:
        return sum(v.get(month, 0.0) for v in self.grid.values())

    def total_pd_for_role(self, role_name: str, working_days_per_month: float) -> float:
        return sum(self.grid.get(role_name, {}).values()) * working_days_per_month
