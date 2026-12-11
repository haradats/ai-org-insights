"""Point-in-time snapshots of members, projects, and API keys, plus a diff."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ai_org_insights.models import to_dict
from ai_org_insights.timeutil import UTC, format_iso

KINDS = ("members", "projects", "keys", "invites")

COMPARE_FIELDS = {
    "members": ("email", "name", "role"),
    "projects": ("name", "status"),
    "keys": ("name", "disabled", "acls", "expires_at", "project_id", "scope"),
    "invites": ("email", "role", "status", "project_ids"),
}


class SnapshotStore:
    def __init__(self, root: Path) -> None:
        self.root = root / "snapshots"

    def save(
        self,
        provider: str,
        account_id: str,
        kind: str,
        records: list[Any],
        when: datetime,
    ) -> Path:
        stamp = when.astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        directory = self._directory(provider, account_id, kind)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "provider": provider,
            "account_id": account_id,
            "kind": kind,
            "taken_at": format_iso(when),
            "records": [to_dict(record) for record in records],
        }
        path = directory / f"{stamp}.json"
        sequence = 1
        while path.exists():
            path = directory / f"{stamp}-{sequence}.json"
            sequence += 1
        _atomic_write(path, payload)
        _atomic_write(directory / "latest.json", payload)
        return path

    def latest(self, provider: str, account_id: str, kind: str) -> dict[str, Any] | None:
        return _read(self._directory(provider, account_id, kind) / "latest.json")

    def previous(self, provider: str, account_id: str, kind: str) -> dict[str, Any] | None:
        directory = self._directory(provider, account_id, kind)
        if not directory.is_dir():
            return None
        stamped = sorted(path for path in directory.glob("*.json") if path.name != "latest.json")
        if len(stamped) < 2:
            return None
        return _read(stamped[-2])

    def _directory(self, provider: str, account_id: str, kind: str) -> Path:
        safe_account = account_id.replace("/", "_")
        return self.root / provider / safe_account / kind


def diff_records(
    older: list[dict[str, Any]],
    newer: list[dict[str, Any]],
    *,
    kind: str,
) -> dict[str, list[Any]]:
    fields = COMPARE_FIELDS.get(kind, ())
    old_map = {_record_id(item): item for item in older}
    new_map = {_record_id(item): item for item in newer}
    added = [new_map[key] for key in sorted(new_map) if key not in old_map]
    removed = [old_map[key] for key in sorted(old_map) if key not in new_map]
    changed: list[dict[str, Any]] = []
    for key in sorted(new_map):
        old_item = old_map.get(key)
        if old_item is None:
            continue
        deltas = []
        for field in fields:
            if old_item.get(field) != new_map[key].get(field):
                deltas.append(
                    {
                        "field": field,
                        "before": old_item.get(field),
                        "after": new_map[key].get(field),
                    }
                )
        if deltas:
            changed.append({"id": key, "changes": deltas})
    return {"added": added, "removed": removed, "changed": changed}


def _record_id(item: dict[str, Any]) -> str:
    return str(item.get("id") or "")


def _read(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)
