===========================================================
  Staffing Planner — User Guide
===========================================================

OVERVIEW
--------
Staffing Planner reads a YAML project file that describes your
teams, timeline, and effort estimates, then generates a
FTE/month allocation table showing how many days each person
should be engaged across the project.

Output options:
  - Terminal table (always shown)
  - Excel workbook (.xlsx) via --export flag


REQUIREMENTS
------------
  - Python 3.11 or newer
  - Dependencies listed in pyproject.toml


INSTALLATION
------------
1. Open a terminal and navigate to the project folder:

     cd path/to/AutoStaff

2. Install dependencies:

     pip install -r requirements.txt

   OR, if you use pyproject.toml:

     pip install .

   To also install developer/test tools:

     pip install ".[dev]"


RUNNING THE APPLICATION
-----------------------
IMPORTANT: Always run commands from the project root folder
(the folder that contains this readme.txt and the src/ directory).

     cd path/to/AutoStaff          <-- do this first, every time

Basic usage — print allocation table to the terminal:

     python -m src.main data/sample_project.yaml

Export to Excel in addition to the terminal output:

     python -m src.main data/sample_project.yaml --export output.xlsx

NOTE: Use "python -m src.main", NOT "python src/main.py".
The -m flag makes Python treat the project root as the module
search path. Running the file directly with "python src/main.py"
causes a "No module named 'src'" error.

If the package was installed via pip install . you can also run:

     staffing-planner data/sample_project.yaml
     staffing-planner data/sample_project.yaml --export output.xlsx


INPUT FILE FORMAT (YAML)
------------------------
Create a .yaml file with four sections:

  config:
    working_days_per_month: 20      # days in a full FTE-month
    effort_tolerance_pct: 10        # allowed deviation (±%) from estimate
    min_allocation: 0.1             # FTE values below this are rounded to 0
    prefer_full_fte: true           # fill months at max FTE before going fractional

  timeline:
    start: "2026-04"                # project start month (YYYY-MM)
    phases:
      - name: "Analysis"
        duration_months: 2
      - name: "Development"
        duration_months: 5

  teams:
    - name: "Backend"
      roles:
        - name: "Backend Developer"
          max_fte: 1.0              # maximum FTE this role can have in any month
          count: 2                  # number of people in this role

  estimates:
    - team: "Backend"
      phase: "Analysis"
      effort_pd: 50                 # total person-days for this team/phase

See data/sample_project.yaml for a complete example.


EXCEL OUTPUT
------------
The exported .xlsx file contains two sheets:

  Allocation Grid
    - Row 1: phase names (merged across their months)
    - Row 2: month labels (YYYY-MM)
    - Rows 3+: one row per person, FTE values colour-coded:
        Green       1.0 FTE  (fully allocated)
        Light green 0.75-0.99
        Yellow      0.50-0.74
        Amber       0.25-0.49
        Orange      0.01-0.24
        Grey        0.0      (not allocated)

  Summary
    - Role Summary:  allocated vs estimated person-days per person
    - Phase Summary: allocated vs estimated person-days per phase,
                     with OK/WARN status
    - Month Summary: total FTE and total person-days per month


RUNNING TESTS
-------------
Run the full test suite:

     pytest

Run with verbose output:

     pytest -v

Run a specific test file:

     pytest tests/test_allocator.py -v


TROUBLESHOOTING
---------------
"No module named 'src'" error
  You must run the application as a module from the project root:

     cd path/to/AutoStaff
     python -m src.main data/sample_project.yaml

  Do NOT run:  python src/main.py   (this breaks the import paths)
  Do NOT run from a different folder — the working directory must
  be the one that contains the src/ subfolder.

UnicodeEncodeError on Windows
  The application uses Console(legacy_windows=False) to handle
  Unicode output. If you still see encoding errors, set your
  terminal to UTF-8: chcp 65001

"team/phase not found" validation error
  Every team and phase name referenced in the estimates section
  must exactly match a name defined in teams and timeline.phases.

Excel file not created
  Ensure openpyxl is installed (pip install openpyxl) and that
  the destination path is not open in another application.
