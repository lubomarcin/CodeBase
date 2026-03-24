"""Allocation constraint rules.

Each rule exposes two methods:
- apply()    — transforms a {month: fte} dict, returning a new dict
- validate() — checks a {month: fte} dict and returns a list of warning strings
               (empty list = no violations)

Rules operate on per-role month allocations (dict[str, float]) rather than the
full grid so they stay pure and easy to test in isolation.
"""
from __future__ import annotations

import math

from src.models.allocation import MonthAlloc


class FullFtePreferenceRule:
    """Distribute effort filling months at max_fte before going fractional.

    apply() is the primary distribution algorithm used by the allocator.
    validate() warns if there are multiple fractional months (indicates the
    rule was not applied or was bypassed).
    """

    def apply(
        self,
        months: list[str],
        max_fte: float,
        effort_pd: float,
        working_days: float,
        min_allocation: float,
    ) -> MonthAlloc:
        """Distribute effort_pd across months, filling at max_fte first.

        Args:
            months:          Ordered list of "YYYY-MM" labels for this phase.
            max_fte:         Maximum FTE for the role (0 < max_fte <= 1.0).
            effort_pd:       Total person-days to distribute.
            working_days:    Working days per month.
            min_allocation:  FTE values below this are dropped to 0.

        Returns:
            {month: fte} mapping for every month in months.
        """
        result: MonthAlloc = {m: 0.0 for m in months}
        if not months or effort_pd <= 0:
            return result

        capacity_per_month = max_fte * working_days
        n_full = min(math.floor(effort_pd / capacity_per_month), len(months))

        for i in range(n_full):
            result[months[i]] = max_fte

        remaining_pd = effort_pd - n_full * capacity_per_month
        # Only process remainder when there are still months available.
        # If n_full == len(months) all months are already at max_fte —
        # genuine over-capacity; nothing more can be placed here.
        if remaining_pd > 1e-9 and n_full < len(months):
            rem_fte = remaining_pd / working_days
            if rem_fte >= min_allocation:
                # Remainder is large enough for its own fractional month.
                result[months[n_full]] = round(min(rem_fte, max_fte), 4)
            elif n_full > 0:
                # Remainder is below min_allocation — absorb into the last
                # full month so the estimate is not under-covered.
                # The absorbed value may slightly exceed max_fte, which is
                # acceptable to guarantee coverage (>=99 % of estimate).
                result[months[n_full - 1]] = round(result[months[n_full - 1]] + rem_fte, 4)
            else:
                # No full months at all (entire effort < one FTE-month).
                # Place at min_allocation floor so MinAllocationRule does
                # not zero it out, guaranteeing the estimate is covered.
                result[months[0]] = round(max(rem_fte, min_allocation), 4)

        return result

    def validate(self, allocations: MonthAlloc, max_fte: float) -> list[str]:
        """Warn if more than one month has a fractional (non-zero, non-max_fte) value."""
        fractional = [
            m for m, fte in allocations.items()
            if fte > 0 and abs(fte - max_fte) > 1e-6
        ]
        if len(fractional) > 1:
            return [
                f"Full-FTE preference violated: {len(fractional)} months have fractional "
                f"allocations ({', '.join(fractional)}). Expected at most one."
            ]
        return []


class EffortToleranceRule:
    """Check that allocated person-days are within ±tolerance% of the estimate."""

    def __init__(self, tolerance_pct: float = 10.0) -> None:
        self.tolerance_pct = tolerance_pct

    def apply(self) -> None:
        """No transformation — this rule only validates."""

    def validate(
        self,
        allocated_pd: float,
        estimated_pd: float,
        label: str = "",
    ) -> list[str]:
        """Return a warning if the delta exceeds tolerance.

        Args:
            allocated_pd:  Total person-days staffed.
            estimated_pd:  Total person-days estimated.
            label:         Context string for the warning message (e.g. "Backend/Analysis").

        Returns:
            List with one warning string if violated, empty list otherwise.
        """
        if estimated_pd == 0:
            if allocated_pd > 0:
                return [f"{label}: allocated {allocated_pd:.1f} PD but estimate is 0"]
            return []

        delta_pct = (allocated_pd - estimated_pd) / estimated_pd * 100
        if abs(delta_pct) > self.tolerance_pct:
            direction = "over" if delta_pct > 0 else "under"
            return [
                f"{label}: {direction}-allocated by {abs(delta_pct):.1f}% "
                f"(staffed {allocated_pd:.1f} PD vs estimated {estimated_pd:.1f} PD, "
                f"tolerance +-{self.tolerance_pct:.0f}%)"
            ]
        return []


class MaxAllocationRule:
    """Ensure no role exceeds its max_fte in any month."""

    def apply(self, allocations: MonthAlloc, max_fte: float) -> MonthAlloc:
        """Return a new allocation dict with all values capped at max_fte."""
        return {m: min(fte, max_fte) for m, fte in allocations.items()}

    def validate(
        self,
        allocations: MonthAlloc,
        max_fte: float,
        role_name: str = "",
    ) -> list[str]:
        """Return a warning for each month that exceeds max_fte."""
        warnings: list[str] = []
        for month, fte in allocations.items():
            if fte > max_fte + 1e-9:
                warnings.append(
                    f"{role_name} [{month}]: FTE {fte:.2f} exceeds max_fte {max_fte:.2f}"
                )
        return warnings


class MinAllocationRule:
    """Round FTE values below a threshold down to 0."""

    def __init__(self, threshold: float = 0.1) -> None:
        self.threshold = threshold

    def apply(self, allocations: MonthAlloc) -> MonthAlloc:
        """Return a new allocation dict with sub-threshold values zeroed."""
        return {
            m: (fte if fte >= self.threshold else 0.0)
            for m, fte in allocations.items()
        }

    def validate(self, allocations: MonthAlloc, role_name: str = "") -> list[str]:
        """Return a warning for each month with a value in (0, threshold)."""
        warnings: list[str] = []
        for month, fte in allocations.items():
            if 0 < fte < self.threshold:
                warnings.append(
                    f"{role_name} [{month}]: FTE {fte:.4f} is below min_allocation "
                    f"{self.threshold:.2f} — should be 0"
                )
        return warnings


class PhaseBoundaryRule:
    """Ensure allocations for a team/phase stay within the phase's date range."""

    def apply(
        self,
        allocations: MonthAlloc,
        phase_months: set[str],
    ) -> MonthAlloc:
        """Return a new allocation dict with values outside phase_months zeroed."""
        return {
            m: (fte if m in phase_months else 0.0)
            for m, fte in allocations.items()
        }

    def validate(
        self,
        allocations: MonthAlloc,
        phase_months: set[str],
        role_name: str = "",
    ) -> list[str]:
        """Return a warning for each non-zero value outside phase_months."""
        warnings: list[str] = []
        for month, fte in allocations.items():
            if fte > 0 and month not in phase_months:
                warnings.append(
                    f"{role_name} [{month}]: FTE {fte:.2f} allocated outside phase boundary"
                )
        return warnings
