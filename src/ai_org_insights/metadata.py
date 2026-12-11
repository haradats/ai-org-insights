"""Optional project metadata: owners and budgets from CSV or YAML."""

from __future__ import annotations

import csv
from pathlib import Path

import yaml

from ai_org_insights.errors import ConfigError
from ai_org_insights.models import ProjectMeta


class ProjectMetadataSource:
    """Plugin interface. Look up owner and budget for a provider project or team."""

    def records(self) -> list[ProjectMeta]:
        return []

    def lookup(self, provider: str, project_id: str | None) -> ProjectMeta | None:
        if not project_id:
            return None
        for record in self.records():
            if record.provider == provider and record.project_id == project_id:
                return record
        return None


class EmptyMetadata(ProjectMetadataSource):
    pass


class MemoryMetadata(ProjectMetadataSource):
    def __init__(self, records: list[ProjectMeta]) -> None:
        self._records = list(records)

    def records(self) -> list[ProjectMeta]:
        return list(self._records)


class FileMetadata(ProjectMetadataSource):
    def __init__(self, path: Path) -> None:
        self.path = path
        self._records = _load_file(path)

    def records(self) -> list[ProjectMeta]:
        return list(self._records)


def load_metadata(path: Path | None) -> ProjectMetadataSource:
    if path is None:
        return EmptyMetadata()
    if not path.is_file():
        raise ConfigError(f"metadata file not found: {path}")
    return FileMetadata(path)


def _load_file(path: Path) -> list[ProjectMeta]:
    suffix = path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        return _load_yaml(path)
    if suffix == ".csv":
        return _load_csv(path)
    raise ConfigError(f"metadata file must be .yaml, .yml, or .csv: {path}")


def _load_yaml(path: Path) -> list[ProjectMeta]:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"could not parse {path}: {exc}") from exc
    if loaded is None:
        return []
    if isinstance(loaded, dict):
        rows = loaded.get("projects", [])
    elif isinstance(loaded, list):
        rows = loaded
    else:
        raise ConfigError(f"metadata YAML must be a list or a projects mapping: {path}")
    if not isinstance(rows, list):
        raise ConfigError(f"metadata projects must be a list: {path}")
    return [_row_to_meta(row, path) for row in rows]


def _load_csv(path: Path) -> list[ProjectMeta]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "project_id" not in reader.fieldnames:
            raise ConfigError(f"metadata CSV needs a project_id column: {path}")
        return [_row_to_meta(row, path) for row in reader]


def _row_to_meta(row: object, path: Path) -> ProjectMeta:
    if not isinstance(row, dict):
        raise ConfigError(f"metadata row must be a mapping: {path}")
    project_id = str(row.get("project_id") or row.get("id") or "").strip()
    provider = str(row.get("provider") or "").strip()
    if not project_id or not provider:
        raise ConfigError(f"metadata rows need provider and project_id: {path}")
    budget_raw = row.get("budget_usd")
    budget: float | None
    if budget_raw is None or str(budget_raw).strip() == "":
        budget = None
    else:
        try:
            budget = float(budget_raw)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"invalid budget_usd for {project_id}: {budget_raw}") from exc
    name = str(row.get("name") or "").strip() or None
    owner = str(row.get("owner") or "").strip() or None
    return ProjectMeta(
        provider=provider,
        project_id=project_id,
        name=name,
        owner=owner,
        budget_usd=budget,
    )
