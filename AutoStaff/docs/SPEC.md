# Staffing Planner — Requirements Specification

## 1. Problem Statement

Given a project with multiple teams, effort estimates per phase, and a timeline, generate an optimal staffing plan as a table where:
- **Rows** = Roles (people/positions)
- **Columns** = Months (within the project timeline)
- **Cell values** = FTE allocation (0.0 to 1.0)

The system should distribute estimated effort (in person-days) across months while respecting configurable business rules.

## 2. Input Data

### 2.1 Teams & Roles
```yaml
teams:
  - name: "Backend Team"
    roles:
      - name: "Senior Developer"
        max_fte: 1.0        # Maximum allocation per month
        count: 2             # Number of people in this role
      - name: "Tech Lead"
        max_fte: 0.8         # Can only allocate 80% (other duties)
        count: 1
```

### 2.2 Timeline & Phases
```yaml
timeline:
  start: "2026-04"
  phases:
    - name: "Analysis"
      duration_months: 2     # April–May 2026
    - name: "Development"
      duration_months: 6     # June–November 2026
    - name: "Testing"
      duration_months: 2     # December 2026–January 2027
    - name: "Deployment"
      duration_months: 1     # February 2027
```
Phases are sequential by default (each starts after the previous ends).

### 2.3 Estimates
```yaml
estimates:
  - team: "Backend Team"
    phase: "Analysis"
    effort_pd: 40           # 40 person-days total for this team in this phase
  - team: "Backend Team"
    phase: "Development"
    effort_pd: 480
```

### 2.4 Configuration / Rules
```yaml
config:
  working_days_per_month: 18.5
  effort_tolerance_pct: 10      # Allow ±10% between allocated and estimated PDs
  min_allocation: 0.1           # Below this, round to 0
  prefer_full_fte: true         # Fill at 1.0 (or max_fte) before going fractional
  allow_parallel_phases: false  # If true, phases can overlap
```

## 3. Output

### 3.1 Allocation Grid
A table showing FTE per role per month:

```
Role                | 2026-04 | 2026-05 | 2026-06 | ... | 2027-02
--------------------|---------|---------|---------|-----|--------
Senior Developer #1 |    1.0  |    0.0  |    1.0  | ... |    0.5
Senior Developer #2 |    0.0  |    1.0  |    1.0  | ... |    0.0
Tech Lead           |    0.8  |    0.8  |    0.8  | ... |    0.3
```

### 3.2 Summary Section
- **Per role**: Total allocated PDs vs estimated PDs, delta
- **Per month**: Total FTEs (headcount), total PDs
- **Per phase**: Staffed PDs vs estimated PDs, delta %, pass/fail against tolerance

### 3.3 Warnings
- Over-allocation (staffed > estimated beyond tolerance)
- Under-allocation (staffed < estimated beyond tolerance)
- Idle months (role allocated 0 for entire phase where team has estimate)
- Exceeds max_fte

## 4. Allocation Algorithm (Stage 2)

### 4.1 High-Level Flow
1. For each team, for each phase:
   a. Determine available months (from phase start/end)
   b. Determine available roles (from team definition)
   c. Calculate total available capacity = sum(role.max_fte × working_days) across months
   d. Distribute estimated effort across roles and months
2. Apply rules/constraints
3. Validate and report

### 4.2 Distribution Strategy (prefer_full_fte = true)
For a given (team, phase) with effort E person-days:
1. Calculate how many full FTE-months fit: N = floor(E / (max_fte × working_days))
2. Fill N months at max_fte for the role
3. Remainder goes into next month as fractional: remainder_fte = (E - N × max_fte × WD) / WD
4. If remainder_fte < min_allocation, absorb into previous month (may slightly exceed estimate within tolerance)

### 4.3 Multi-Role Distribution
When a team has multiple roles and an estimate:
- Distribute proportionally by role count, or
- Allow explicit per-role estimate splits in input (optional override)

## 5. Development Stages

### Stage 1: Data Models & YAML Loader
- Implement all Pydantic models
- YAML loading with validation
- Sample data file
- Tests for validation (valid input, missing fields, invalid values)

### Stage 2: Allocation Engine
- Core allocator function
- Rule implementations
- Validator
- Comprehensive tests

### Stage 3: CLI Output
- Rich table display
- Summary statistics
- Warning display
- Excel export

### Stage 4: Scenario Comparison (future)
- Multiple input files → side-by-side comparison
- Diff highlighting

### Stage 5: Web Frontend (future)
- FastAPI backend
- Interactive table editing
- Scenario management

## 6. Example Scenario

Input: Backend Team with 2 Senior Devs, 1 Tech Lead. Development phase = 6 months, estimate = 480 PD.

Expected allocation approach:
- Total capacity needed: 480 PD
- 2 Senior Devs × 1.0 FTE × 20 WD × 6 months = 240 PD (each Dev contributes 120 PD over 6 months at full capacity... actually 2 devs × 6 months × 20 = 240 PD)
- Wait, let's recalculate: 2 devs × 1.0 × 20 × 6 = 240 PD, plus 1 TL × 0.8 × 20 × 6 = 96 PD = 336 PD total capacity
- 480 PD > 336 PD → WARNING: insufficient capacity
- Allocator fills all roles at max for all 6 months, reports shortfall of 144 PD
