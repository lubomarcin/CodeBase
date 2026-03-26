# Staffing Planner

## Project Overview
A Python application that generates staffing allocation plans (FTE/month tables) from team estimates, timelines, and resource constraints. The output is a grid: rows = roles/people, columns = months, cell values = 0.0–1.0 (FTE allocation).

## Tech Stack
- Python 3.11+
- Pydantic v2 for data models and validation
- YAML for input configuration files
- `rich` for CLI table output
- `openpyxl` for Excel export
- `pytest` for testing
- FastAPI + HTMX (future web frontend — not yet implemented)

## Project Structure
```
staffing-planner/
├── CLAUDE.md              # This file — project instructions
├── pyproject.toml         # Dependencies and project config
├── README.md              # User-facing documentation
├── data/                  # Sample input YAML files
│   └── sample_project.yaml
├── docs/                  # Specs and design docs
│   └── SPEC.md            # Detailed requirements spec
├── src/
│   ├── __init__.py
│   ├── main.py            # CLI entry point
│   ├── models/            # Pydantic data models
│   │   ├── __init__.py
│   │   ├── team.py        # Team, Role models
│   │   ├── timeline.py    # Phase, Timeline models
│   │   ├── estimate.py    # Estimate, Effort models
│   │   └── allocation.py  # AllocationGrid, AllocationCell
│   ├── engine/            # Core allocation logic
│   │   ├── __init__.py
│   │   ├── allocator.py   # Main allocation algorithm
│   │   ├── rules.py       # Constraint rules (full FTE preference, delta tolerance, etc.)
│   │   └── validator.py   # Post-allocation validation
│   ├── io/                # Input/output handling
│   │   ├── __init__.py
│   │   ├── yaml_loader.py # Load & validate YAML input
│   │   ├── cli_output.py  # Rich table output to terminal
│   │   └── excel_export.py# Export grid to .xlsx
│   └── config.py          # App-level settings and defaults
├── tests/
│   ├── __init__.py
│   ├── test_models.py
│   ├── test_allocator.py
│   ├── test_rules.py
│   ├── test_yaml_loader.py
│   └── test_excel_export.py
└── .gitignore
```

## Commands
- `python -m src.main data/sample_project.yaml` — Run allocation and print table
- `python -m src.main data/sample_project.yaml --export output.xlsx` — Export to Excel
- `pytest` — Run all tests
- `pytest tests/test_allocator.py -v` — Run allocator tests with verbose output

## Architecture Decisions
- All input data flows through Pydantic models for validation
- The allocator is a pure function: takes validated input → returns AllocationGrid
- Rules/constraints are separate callable objects in `rules.py` (strategy pattern)
- AllocationGrid is a dict[str, dict[str, float]] → {role_name: {month_label: fte_value}}
- Months are represented as "YYYY-MM" strings (e.g., "2026-01")

## Coding Conventions
- Use type hints everywhere
- Use Pydantic v2 model_validator for cross-field validation
- Prefer dataclasses only for simple internal value objects; Pydantic for anything with validation
- Functions that can fail should return explicit error types, not raise exceptions in the happy path
- f-strings for string formatting
- All monetary/effort values use Decimal or float with explicit rounding
- Person-days are the canonical effort unit (1 FTE × 1 month = ~20 person-days)

## Key Domain Concepts
- **FTE**: Full-Time Equivalent, value 0.0–1.0 per month
- **Person-day (PD)**: 1 day of 1 person's work. 1 FTE/month ≈ 18.5 PD
- **Phase**: A named time period (e.g., "Analysis", "Development") with start month and duration
- **Estimate**: Total person-days needed per team per phase
- **Allocation rule**: A constraint applied during or after allocation (e.g., prefer 1.0 FTE, allow +10% effort delta)

## Allocation Rules (must be configurable)
1. **Full FTE preference**: Fill months at 1.0 before using fractional values
2. **Effort tolerance**: Allow configurable delta (default +10%) between staffed PDs and estimated PDs
3. **Max allocation**: A role cannot exceed its defined max_fte (default 1.0) in any month
4. **Phase boundaries**: Allocation for a team's estimate stays within the phase's date range
5. **Minimum allocation**: Below a configurable threshold (default 0.1), round down to 0
6. **Continuous allocation**: A role should be allocated continuously if possible (e.g. start later in the first phase, end earlier in the  last phase)

## Testing Requirements
- Every rule must have its own test with at least 3 cases (normal, boundary, violation)
- Allocator tests must cover: exact fit, over-estimate, under-estimate, multi-phase, overlapping phases
- Use pytest fixtures for common test data
- Test files mirror source structure (test_allocator.py tests engine/allocator.py)

## Things to Avoid
- Do NOT use pandas for the core logic (too heavy for this; use dicts/lists)
- Do NOT hardcode working days per month; make it configurable (default: 18.5)
- Do NOT mix UI logic with allocation logic
- Do NOT use global state
