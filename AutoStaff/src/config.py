"""Application-level configuration and defaults."""
from pydantic import BaseModel, field_validator


class AppConfig(BaseModel):
    """Global settings that control allocation behaviour."""

    working_days_per_month: float = 18.5
    effort_tolerance_pct: float = 10.0   # ±N % allowed delta between staffed and estimated PDs
    min_allocation: float = 0.1          # FTE values below this are rounded down to 0
    prefer_full_fte: bool = True         # Fill months at max_fte before going fractional
    allow_parallel_phases: bool = False  # If True, phases may overlap

    # Capacity adjustment feature flags and defaults
    capacity_adjustment_enabled: bool = False      # Master switch; disabled by default
    enable_pre_allocation_adjustment: bool = False # Auto-apply recommendations before allocation
    lower_bound_pct: float = 1.0   # Capacity may be at most N% below estimate
    upper_bound_pct: float = 10.0  # Capacity may be at most N% above estimate

    @field_validator("working_days_per_month")
    @classmethod
    def positive_working_days(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("working_days_per_month must be positive")
        return v

    @field_validator("effort_tolerance_pct")
    @classmethod
    def non_negative_tolerance(cls, v: float) -> float:
        if v < 0:
            raise ValueError("effort_tolerance_pct must be >= 0")
        return v

    @field_validator("min_allocation")
    @classmethod
    def valid_min_allocation(cls, v: float) -> float:
        if not (0.0 <= v < 1.0):
            raise ValueError("min_allocation must be in [0.0, 1.0)")
        return v

    @field_validator("lower_bound_pct", "upper_bound_pct")
    @classmethod
    def non_negative_bound(cls, v: float) -> float:
        if not (0.0 <= v <= 100.0):
            raise ValueError("bound must be in [0.0, 100.0]")
        return v
