"""Tests for src/engine/rules.py — at least 3 cases per rule (normal, boundary, violation)."""
import pytest

from src.engine.rules import (
    FullFtePreferenceRule,
    EffortToleranceRule,
    MaxAllocationRule,
    MinAllocationRule,
    PhaseBoundaryRule,
)

MONTHS_2 = ["2026-04", "2026-05"]
MONTHS_3 = ["2026-04", "2026-05", "2026-06"]
MONTHS_6 = ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09"]
WD = 20.0  # working days per month
MIN_ALLOC = 0.1


# ===========================================================================
# FullFtePreferenceRule
# ===========================================================================

class TestFullFtePreferenceRuleApply:
    rule = FullFtePreferenceRule()

    # --- normal ---

    def test_exact_fit_fills_all_months_at_max_fte(self):
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=40.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result == {"2026-04": 1.0, "2026-05": 1.0}

    def test_fractional_remainder_goes_into_next_month(self):
        # 30 PD → 1 full month (20 PD) + 0.5 FTE remainder
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=30.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(1.0)
        assert result["2026-05"] == pytest.approx(0.5)

    def test_partial_fill_no_full_months(self):
        # 5 PD → 0 full months; 5/(2×20)=0.125 FTE spread as uniform taper
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=5.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(0.125)
        assert result["2026-05"] == pytest.approx(0.125)

    def test_multi_phase_months_with_partial_last(self):
        # 50 PD over 3 months (max 60 PD capacity) → 2 full + 0.5 FTE
        result = self.rule.apply(MONTHS_3, max_fte=1.0, effort_pd=50.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(1.0)
        assert result["2026-05"] == pytest.approx(1.0)
        assert result["2026-06"] == pytest.approx(0.5)

    def test_max_fte_less_than_one(self):
        # 0.8 max_fte, 2 months → capacity = 32 PD; effort 24 PD → 1.5 months
        result = self.rule.apply(MONTHS_2, max_fte=0.8, effort_pd=24.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(0.8)
        assert result["2026-05"] == pytest.approx(0.4)  # 8 PD / 20 WD

    # --- boundary ---

    def test_effort_exactly_zero_returns_all_zeros(self):
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=0.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert all(v == 0.0 for v in result.values())

    def test_single_month(self):
        result = self.rule.apply(["2026-04"], max_fte=1.0, effort_pd=15.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(0.75)

    def test_single_month_exact_full_fte(self):
        result = self.rule.apply(["2026-04"], max_fte=1.0, effort_pd=20.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(1.0)

    # --- violation / edge ---

    def test_remainder_below_min_allocation_absorbed_into_last_full_month(self):
        # 21 PD → 1 full (20 PD) + 1 PD remainder = 0.05 FTE < 0.1 threshold
        # → absorbed into month 1 (1.0 + 0.05 = 1.05) so estimate is fully covered
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=21.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(1.05)
        assert result["2026-05"] == pytest.approx(0.0)
        # total allocated PD must be >= effort_pd (coverage guarantee)
        total_pd = sum(result.values()) * WD
        assert total_pd >= 21.0 - 1e-6

    def test_tiny_effort_no_full_months_placed_at_min_allocation(self):
        # 0.5 PD → 0 full months, rem_fte=0.025 < 0.1 → raised to min_allocation
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=0.5, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(MIN_ALLOC)
        assert result["2026-05"] == pytest.approx(0.0)
        total_pd = sum(result.values()) * WD
        assert total_pd >= 0.5 - 1e-6

    def test_effort_exceeds_capacity_fills_all_at_max_fte(self):
        # 60 PD but only 2 months × 20 WD = 40 PD capacity
        result = self.rule.apply(MONTHS_2, max_fte=1.0, effort_pd=60.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result["2026-04"] == pytest.approx(1.0)
        assert result["2026-05"] == pytest.approx(1.0)

    def test_empty_months_list_returns_empty(self):
        result = self.rule.apply([], max_fte=1.0, effort_pd=40.0, working_days=WD, min_allocation=MIN_ALLOC)
        assert result == {}


class TestFullFtePreferenceRuleValidate:
    rule = FullFtePreferenceRule()

    def test_no_fractional_months_no_warning(self):
        alloc = {"2026-04": 1.0, "2026-05": 1.0, "2026-06": 0.0}
        assert self.rule.validate(alloc, max_fte=1.0) == []

    def test_single_fractional_month_no_warning(self):
        alloc = {"2026-04": 1.0, "2026-05": 0.5, "2026-06": 0.0}
        assert self.rule.validate(alloc, max_fte=1.0) == []

    def test_multiple_fractional_months_warns(self):
        # Non-uniform fractional values are a violation (not a valid taper)
        alloc = {"2026-04": 0.8, "2026-05": 0.6, "2026-06": 0.4}
        warnings = self.rule.validate(alloc, max_fte=1.0)
        assert len(warnings) == 1
        assert "3 months" in warnings[0]
        assert "non-uniform" in warnings[0]

    def test_uniform_taper_no_warning(self):
        # Full months followed by uniform taper months — valid taper pattern
        alloc = {"2026-04": 1.0, "2026-05": 1.0, "2026-06": 0.25, "2026-07": 0.25}
        assert self.rule.validate(alloc, max_fte=1.0) == []

    def test_all_zeros_no_warning(self):
        alloc = {"2026-04": 0.0, "2026-05": 0.0}
        assert self.rule.validate(alloc, max_fte=1.0) == []


# ===========================================================================
# EffortToleranceRule
# ===========================================================================

class TestEffortToleranceRule:
    rule = EffortToleranceRule(tolerance_pct=10.0)

    # --- normal ---

    def test_within_tolerance_no_warning(self):
        # 100 estimated, 105 allocated → 5% delta → ok
        assert self.rule.validate(105.0, 100.0, "T/P") == []

    def test_exact_match_no_warning(self):
        assert self.rule.validate(100.0, 100.0, "T/P") == []

    def test_under_allocated_within_tolerance_no_warning(self):
        # 100 estimated, 92 allocated → 8% under → ok
        assert self.rule.validate(92.0, 100.0, "T/P") == []

    # --- boundary ---

    def test_exactly_at_tolerance_upper_no_warning(self):
        # exactly 10% over
        assert self.rule.validate(110.0, 100.0, "T/P") == []

    def test_exactly_at_tolerance_lower_no_warning(self):
        # exactly 10% under
        assert self.rule.validate(90.0, 100.0, "T/P") == []

    # --- violation ---

    def test_over_tolerance_upper_warns(self):
        # 100 estimated, 115 allocated → 15% over → violation
        warnings = self.rule.validate(115.0, 100.0, "Backend/Dev")
        assert len(warnings) == 1
        assert "over" in warnings[0]
        assert "15.0%" in warnings[0]

    def test_over_tolerance_lower_warns(self):
        # 100 estimated, 85 allocated → 15% under → violation
        warnings = self.rule.validate(85.0, 100.0, "Backend/Dev")
        assert len(warnings) == 1
        assert "under" in warnings[0]

    def test_zero_estimate_with_allocation_warns(self):
        warnings = self.rule.validate(10.0, 0.0, "QA/Analysis")
        assert len(warnings) == 1

    def test_zero_estimate_zero_allocation_no_warning(self):
        assert self.rule.validate(0.0, 0.0, "QA/Analysis") == []

    def test_custom_tolerance(self):
        strict = EffortToleranceRule(tolerance_pct=5.0)
        # 8% over → ok at 10%, violation at 5%
        assert strict.validate(108.0, 100.0, "X") != []
        lenient = EffortToleranceRule(tolerance_pct=20.0)
        assert lenient.validate(108.0, 100.0, "X") == []

    def test_apply_is_noop(self):
        # apply() should return None and not raise
        assert self.rule.apply() is None


# ===========================================================================
# MaxAllocationRule
# ===========================================================================

class TestMaxAllocationRule:
    rule = MaxAllocationRule()

    # --- normal ---

    def test_values_within_max_fte_unchanged(self):
        alloc = {"2026-04": 0.8, "2026-05": 1.0}
        result = self.rule.apply(alloc, max_fte=1.0)
        assert result == {"2026-04": 0.8, "2026-05": 1.0}

    def test_no_warnings_when_within_limit(self):
        alloc = {"2026-04": 0.8, "2026-05": 1.0}
        assert self.rule.validate(alloc, max_fte=1.0, role_name="Dev") == []

    # --- boundary ---

    def test_value_exactly_at_max_fte_unchanged(self):
        alloc = {"2026-04": 0.8}
        result = self.rule.apply(alloc, max_fte=0.8)
        assert result["2026-04"] == pytest.approx(0.8)
        assert self.rule.validate(alloc, max_fte=0.8) == []

    def test_zero_values_unchanged(self):
        alloc = {"2026-04": 0.0, "2026-05": 0.0}
        result = self.rule.apply(alloc, max_fte=1.0)
        assert all(v == 0.0 for v in result.values())

    # --- violation ---

    def test_value_above_max_fte_capped(self):
        alloc = {"2026-04": 1.2, "2026-05": 0.5}
        result = self.rule.apply(alloc, max_fte=1.0)
        assert result["2026-04"] == pytest.approx(1.0)
        assert result["2026-05"] == pytest.approx(0.5)

    def test_validate_warns_for_exceeded_month(self):
        alloc = {"2026-04": 1.2, "2026-05": 0.5}
        warnings = self.rule.validate(alloc, max_fte=1.0, role_name="Lead")
        assert len(warnings) == 1
        assert "2026-04" in warnings[0]
        assert "Lead" in warnings[0]

    def test_validate_warns_for_every_exceeded_month(self):
        alloc = {"2026-04": 1.5, "2026-05": 1.1, "2026-06": 0.8}
        warnings = self.rule.validate(alloc, max_fte=1.0)
        assert len(warnings) == 2

    def test_apply_does_not_mutate_input(self):
        alloc = {"2026-04": 1.5}
        _ = self.rule.apply(alloc, max_fte=1.0)
        assert alloc["2026-04"] == 1.5  # original unchanged


# ===========================================================================
# MinAllocationRule
# ===========================================================================

class TestMinAllocationRule:
    rule = MinAllocationRule(threshold=0.1)

    # --- normal ---

    def test_values_at_or_above_threshold_unchanged(self):
        alloc = {"2026-04": 0.5, "2026-05": 1.0, "2026-06": 0.1}
        result = self.rule.apply(alloc)
        assert result == {"2026-04": 0.5, "2026-05": 1.0, "2026-06": 0.1}

    def test_no_warnings_when_no_sub_threshold_values(self):
        alloc = {"2026-04": 0.5, "2026-05": 0.0}
        assert self.rule.validate(alloc, role_name="Dev") == []

    def test_zeros_untouched(self):
        alloc = {"2026-04": 0.0, "2026-05": 0.0}
        result = self.rule.apply(alloc)
        assert all(v == 0.0 for v in result.values())

    # --- boundary ---

    def test_value_exactly_at_threshold_not_zeroed(self):
        alloc = {"2026-04": 0.1}
        result = self.rule.apply(alloc)
        assert result["2026-04"] == pytest.approx(0.1)

    def test_value_just_below_threshold_zeroed(self):
        alloc = {"2026-04": 0.09}
        result = self.rule.apply(alloc)
        assert result["2026-04"] == pytest.approx(0.0)

    # --- violation ---

    def test_value_below_threshold_zeroed(self):
        alloc = {"2026-04": 0.05, "2026-05": 0.8}
        result = self.rule.apply(alloc)
        assert result["2026-04"] == pytest.approx(0.0)
        assert result["2026-05"] == pytest.approx(0.8)

    def test_validate_warns_for_sub_threshold_values(self):
        alloc = {"2026-04": 0.05}
        warnings = self.rule.validate(alloc, role_name="QA Lead")
        assert len(warnings) == 1
        assert "QA Lead" in warnings[0]
        assert "2026-04" in warnings[0]

    def test_validate_warns_for_each_sub_threshold_month(self):
        alloc = {"2026-04": 0.05, "2026-05": 0.02, "2026-06": 0.5}
        warnings = self.rule.validate(alloc)
        assert len(warnings) == 2

    def test_custom_threshold(self):
        rule = MinAllocationRule(threshold=0.25)
        alloc = {"2026-04": 0.2, "2026-05": 0.3}
        result = rule.apply(alloc)
        assert result["2026-04"] == pytest.approx(0.0)
        assert result["2026-05"] == pytest.approx(0.3)

    def test_apply_does_not_mutate_input(self):
        alloc = {"2026-04": 0.05}
        _ = self.rule.apply(alloc)
        assert alloc["2026-04"] == 0.05


# ===========================================================================
# PhaseBoundaryRule
# ===========================================================================

class TestPhaseBoundaryRule:
    rule = PhaseBoundaryRule()
    phase_months = {"2026-04", "2026-05", "2026-06"}

    # --- normal ---

    def test_all_values_within_phase_unchanged(self):
        alloc = {"2026-04": 1.0, "2026-05": 0.8, "2026-06": 0.5}
        result = self.rule.apply(alloc, self.phase_months)
        assert result == alloc

    def test_no_warnings_when_within_boundary(self):
        alloc = {"2026-04": 1.0, "2026-05": 0.5}
        assert self.rule.validate(alloc, self.phase_months, "Dev") == []

    def test_zero_value_outside_boundary_no_warning(self):
        # Zero values outside the phase are fine (already zero)
        alloc = {"2026-04": 1.0, "2026-07": 0.0}
        assert self.rule.validate(alloc, self.phase_months) == []

    # --- boundary ---

    def test_value_in_last_phase_month_kept(self):
        alloc = {"2026-06": 0.5, "2026-07": 0.0}
        result = self.rule.apply(alloc, self.phase_months)
        assert result["2026-06"] == pytest.approx(0.5)
        assert result["2026-07"] == pytest.approx(0.0)

    def test_value_in_first_phase_month_kept(self):
        alloc = {"2026-03": 0.5, "2026-04": 1.0}
        result = self.rule.apply(alloc, self.phase_months)
        assert result["2026-03"] == pytest.approx(0.0)
        assert result["2026-04"] == pytest.approx(1.0)

    # --- violation ---

    def test_value_outside_phase_zeroed(self):
        alloc = {"2026-04": 1.0, "2026-07": 0.5}
        result = self.rule.apply(alloc, self.phase_months)
        assert result["2026-04"] == pytest.approx(1.0)
        assert result["2026-07"] == pytest.approx(0.0)

    def test_validate_warns_for_out_of_boundary_allocation(self):
        alloc = {"2026-04": 1.0, "2026-07": 0.5}
        warnings = self.rule.validate(alloc, self.phase_months, "Backend Dev")
        assert len(warnings) == 1
        assert "2026-07" in warnings[0]
        assert "Backend Dev" in warnings[0]

    def test_validate_warns_for_each_out_of_boundary_month(self):
        alloc = {"2026-07": 0.5, "2026-08": 0.3, "2026-04": 1.0}
        warnings = self.rule.validate(alloc, self.phase_months)
        assert len(warnings) == 2

    def test_apply_does_not_mutate_input(self):
        alloc = {"2026-07": 0.5}
        _ = self.rule.apply(alloc, self.phase_months)
        assert alloc["2026-07"] == 0.5
