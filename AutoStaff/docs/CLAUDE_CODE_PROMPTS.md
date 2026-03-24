# Claude Code — Prompt Playbook

This file contains the exact prompts (tasks) to give Claude Code, in order.
Open your terminal in the `staffing-planner/` directory and run `claude`.

Claude Code will automatically read `CLAUDE.md` when it starts, so it already
knows the project structure, conventions, and rules.

---

## Before You Start

1. Install Claude Code (native installer recommended):
   - **macOS/Linux**: `curl -fsSL https://claude.ai/install.sh | bash`
   - **macOS (Homebrew)**: `brew install --cask claude-code`
   - **Windows (PowerShell)**: `irm https://claude.ai/install.ps1 | iex`
   - **Windows (WinGet)**: `winget install Anthropic.ClaudeCode`

2. You need a paid Claude subscription (Pro $20/mo minimum) or Anthropic Console API credits.

3. Open a terminal, navigate to the `staffing-planner/` folder, and run:
   ```
   claude
   ```
   It will open your browser for one-time authentication, then you're ready.

4. On first launch, Claude Code reads `CLAUDE.md` automatically. You can verify
   by asking: "What do you know about this project?"

---

## Stage 1: Data Models & YAML Loader

### Prompt 1.1 — Pydantic Models
```
Read CLAUDE.md and docs/SPEC.md, then implement all Pydantic models in
src/models/. Create:
- team.py: Role and Team models
- timeline.py: Phase and Timeline models  
- estimate.py: Estimate model
- allocation.py: AllocationGrid and AllocationCell models

Use Pydantic v2 with proper validation (max_fte between 0 and 1, 
duration_months > 0, effort_pd >= 0, etc). Add model_validators where
cross-field validation is needed. Include docstrings.
```

### Prompt 1.2 — YAML Loader
```
Implement src/io/yaml_loader.py that loads a YAML file like
data/sample_project.yaml and returns validated Pydantic models.
The loader should:
- Parse all four sections (config, timeline, teams, estimates)
- Validate that every estimate references an existing team and phase name
- Calculate and store each phase's start_month and end_month based on
  the timeline start date and sequential durations
- Return a ProjectInput model (create it) that holds everything together
- Raise clear error messages for invalid input
```

### Prompt 1.3 — Tests for Stage 1
```
Write tests in tests/test_models.py and tests/test_yaml_loader.py.

For models: test valid construction, test validation errors (negative FTE,
zero duration, etc.), test edge cases (0.0 FTE, 1.0 FTE boundary).

For yaml_loader: test loading sample_project.yaml successfully, test
missing required fields, test invalid team/phase references in estimates,
test phase date calculation.

Use pytest fixtures for shared test data.
```

### Verify Stage 1
```
Run pytest and make sure all tests pass. Also run:
python -m src.main data/sample_project.yaml
to verify the loader works end-to-end (update main.py to actually load).
```

---

## Stage 2: Allocation Engine

### Prompt 2.1 — Rules
```
Implement the allocation rules in src/engine/rules.py. Each rule should
be a callable class with a clear interface. Implement:
1. FullFtePreferenceRule — prefers 1.0 (or max_fte) allocation over fractional
2. EffortToleranceRule — checks if allocated PDs are within ±tolerance% of estimate
3. MaxAllocationRule — ensures no role exceeds max_fte in any month
4. MinAllocationRule — rounds allocations below threshold to 0
5. PhaseBoundaryRule — ensures allocations stay within phase date ranges

Each rule should have an apply() method and a validate() method.
Write tests in tests/test_rules.py with at least 3 cases per rule.
```

### Prompt 2.2 — Core Allocator
```
Implement the main allocation algorithm in src/engine/allocator.py.

The allocator function takes a ProjectInput and returns an AllocationGrid.
Algorithm:
1. For each (team, phase) pair that has an estimate:
   a. Get the phase's months and the team's roles
   b. Calculate total effort to distribute
   c. Split effort across roles (proportional to count × max_fte)
   d. For each role, fill months at max_fte first (prefer_full_fte),
      then use fractional for remainder
   e. Apply MinAllocationRule to clean up tiny values
2. Run all validation rules on the completed grid
3. Return grid + list of warnings

Write comprehensive tests in tests/test_allocator.py covering:
exact fit, over-capacity, under-capacity, single role, multi-role,
multi-phase, fractional remainders.
```

### Prompt 2.3 — Validator
```
Implement src/engine/validator.py that takes an AllocationGrid and
ProjectInput, runs all rules, and returns a ValidationReport with:
- per_role_summary: {role: {allocated_pd, estimated_pd, delta_pct}}
- per_phase_summary: {phase: {allocated_pd, estimated_pd, delta_pct, pass/fail}}
- per_month_summary: {month: {total_fte, total_pd}}
- warnings: list of human-readable warning strings
```

---

## Stage 3: CLI Output & Export

### Prompt 3.1 — Rich Table Output
```
Implement src/io/cli_output.py using the rich library to display:
1. The main allocation grid as a formatted table (roles × months)
   - Color-code cells: green for 1.0, yellow for 0.5-0.9, red for 0
   - Show phase headers above the month columns
2. Summary table with totals per role and per month
3. Warnings section with yellow/red highlighting

Update src/main.py to wire everything together:
load YAML → run allocator → display table → optionally export.
```

### Prompt 3.2 — Excel Export
```
Implement src/io/excel_export.py using openpyxl to export the
allocation grid to .xlsx with:
- Formatted header row with month labels
- Role names in first column
- Cell values with 1 decimal place
- Conditional formatting (color scale green→yellow→red)
- Summary sheet with totals and delta analysis
- Phase labels as merged header cells above months
```

---

## Later Stages (save for future sessions)

### Stage 4 — Scenario Comparison
```
Add ability to load multiple YAML files and compare their allocation
grids side by side. Show diffs in FTE values and total effort.
```

### Stage 5 — Web Frontend
```
Create a FastAPI app in src/web/ with:
- POST /allocate endpoint accepting YAML or JSON
- GET / serving an HTMX page with the allocation table
- Inline cell editing that recalculates on change
```

---

## Tips for Working with Claude Code

- If Claude Code suggests changes you're unsure about, ask it to explain
  before approving
- Use `/init` command on first run to let Claude analyze your project
- After each stage, commit your code: `git add -A && git commit -m "Stage N complete"`
- If tests fail, paste the error output and ask Claude to fix it
- You can say "run the tests" and Claude Code will execute pytest for you
