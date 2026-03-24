# Staffing Planner

Generate staffing allocation plans from team estimates, timelines, and resource constraints.

## What It Does

Takes a YAML file describing your project (teams, roles, phases, effort estimates) and produces an FTE/month allocation table — showing exactly how much of each person's time should be allocated per month.

## Quick Start

```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate   # Linux/Mac
# .venv\Scripts\activate    # Windows

# Install dependencies
pip install -e ".[dev]"

# Run with sample data
python -m src.main data/sample_project.yaml

# Run tests
pytest
```

## Input Format

See `data/sample_project.yaml` for a complete example. The input YAML has four sections:

- **config** — Working days per month, tolerance, allocation rules
- **timeline** — Project start date and sequential phases with durations
- **teams** — Team definitions with named roles, max FTE, and headcount
- **estimates** — Effort in person-days per team per phase

## Development Stages

1. **Data Models & YAML Loader** — Pydantic models, input validation
2. **Allocation Engine** — Core algorithm distributing effort to the grid
3. **CLI Output & Export** — Rich terminal tables, Excel export
4. **Scenario Comparison** — Compare multiple staffing plans
5. **Web Frontend** — Interactive browser-based UI (FastAPI + HTMX)

## Project Structure

See `CLAUDE.md` for the full project structure and coding conventions.
