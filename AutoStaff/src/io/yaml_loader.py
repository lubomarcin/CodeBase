"""YAML loader — parses and validates a project input file into ProjectInput."""
from __future__ import annotations

import yaml
from pathlib import Path
from pydantic import ValidationError

from src.config import AppConfig
from src.models.team import CapacityAdjustmentConfig, Role, Team
from src.models.timeline import Phase, Timeline
from src.models.estimate import Estimate
from src.models.project import ProjectInput


def load_project(path: str | Path) -> ProjectInput:
    """Load and validate a project YAML file.

    Args:
        path: Path to the YAML file.

    Returns:
        A fully validated ProjectInput.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the YAML is structurally invalid or fails validation.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Project file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        try:
            raw = yaml.safe_load(fh)
        except yaml.YAMLError as exc:
            raise ValueError(f"Failed to parse YAML: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("YAML file must contain a mapping at the top level")

    try:
        config = _parse_config(raw)
        timeline = _parse_timeline(raw)
        teams = _parse_teams(raw)
        estimates = _parse_estimates(raw)
        return ProjectInput(
            config=config,
            timeline=timeline,
            teams=teams,
            estimates=estimates,
        )
    except ValidationError as exc:
        raise ValueError(f"Validation error in '{path}':\n{exc}") from exc


# ---------------------------------------------------------------------------
# Section parsers
# ---------------------------------------------------------------------------

def _parse_config(raw: dict) -> AppConfig:
    section = raw.get("config", {})
    if not isinstance(section, dict):
        raise ValueError("'config' section must be a mapping")
    return AppConfig(**section)


def _parse_timeline(raw: dict) -> Timeline:
    section = raw.get("timeline")
    if section is None:
        raise ValueError("Missing required section: 'timeline'")
    if not isinstance(section, dict):
        raise ValueError("'timeline' section must be a mapping")

    start = section.get("start")
    if start is None:
        raise ValueError("'timeline.start' is required")

    phases_raw = section.get("phases")
    if not phases_raw:
        raise ValueError("'timeline.phases' must be a non-empty list")

    phases = [Phase(**p) for p in phases_raw]
    return Timeline(start=str(start), phases=phases)


def _parse_teams(raw: dict) -> list[Team]:
    section = raw.get("teams")
    if not section:
        raise ValueError("Missing required section: 'teams' (must be a non-empty list)")

    teams: list[Team] = []
    for i, team_raw in enumerate(section):
        if not isinstance(team_raw, dict):
            raise ValueError(f"teams[{i}] must be a mapping")

        roles_raw = team_raw.get("roles")
        if not roles_raw:
            raise ValueError(
                f"teams[{i}] ('{team_raw.get('name', '?')}') must have at least one role"
            )
        roles = [Role(**r) for r in roles_raw]
        capacity_adj: CapacityAdjustmentConfig | None = None
        if "capacity_adjustment" in team_raw:
            adj_raw = team_raw["capacity_adjustment"]
            if not isinstance(adj_raw, dict):
                raise ValueError(
                    f"teams[{i}] ('{team_raw.get('name', '?')}') "
                    f"'capacity_adjustment' must be a mapping"
                )
            capacity_adj = CapacityAdjustmentConfig(**adj_raw)
        teams.append(
            Team(name=team_raw["name"], roles=roles, capacity_adjustment=capacity_adj)
        )

    return teams


def _parse_estimates(raw: dict) -> list[Estimate]:
    section = raw.get("estimates")
    if section is None:
        return []  # estimates are optional (project may not have any yet)

    estimates: list[Estimate] = []
    for i, est_raw in enumerate(section):
        if not isinstance(est_raw, dict):
            raise ValueError(f"estimates[{i}] must be a mapping")
        estimates.append(Estimate(**est_raw))

    return estimates
