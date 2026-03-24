"""Staffing Planner — CLI entry point."""
import argparse
import sys

from rich.console import Console

from src.io.yaml_loader import load_project
from src.engine.allocator import allocate
from src.engine.validator import validate
from src.io.cli_output import print_allocation
from src.io.excel_export import export_to_excel


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a staffing allocation plan from a YAML project file."
    )
    parser.add_argument(
        "input_file",
        help="Path to the project YAML file (e.g., data/sample_project.yaml)",
    )
    parser.add_argument(
        "--export",
        metavar="FILE",
        help="Export the allocation grid to an Excel file (.xlsx)",
    )
    args = parser.parse_args()

    console = Console(legacy_windows=False)

    try:
        project = load_project(args.input_file)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        sys.exit(1)

    grid, _allocator_warnings = allocate(project)
    report = validate(grid, project)

    print_allocation(grid, project, report, console=console)

    if args.export:
        try:
            export_to_excel(grid, project, report, args.export)
            console.print(f"[green]Exported to '{args.export}'[/green]")
        except Exception as exc:  # noqa: BLE001
            console.print(f"[bold red]Export error:[/bold red] {exc}")
            sys.exit(1)


if __name__ == "__main__":
    main()
