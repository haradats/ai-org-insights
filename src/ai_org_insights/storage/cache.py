"""JSON cache for provider snapshots of costs and usage.

Past months are reused. The current month is fetched again unless the caller
is only reading what was just stored. This replaces the cache helpers that
used to live beside the monthly cost report.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TypeVar

from ai_org_insights.models import CostRecord, UsageRecord
from ai_org_insights.timeutil import month_bounds, month_label, months_overlapping

T = TypeVar("T", CostRecord, UsageRecord)


class JsonCache:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, kind: str, provider: str, account_id: str, month: str) -> Path:
        safe_account = account_id.replace("/", "_")
        return self.root / kind / provider / safe_account / f"{month}.json"

    def load(self, kind: str, provider: str, account_id: str, month: str) -> list[dict] | None:
        path = self.path(kind, provider, account_id, month)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            return None
        return [item for item in records if isinstance(item, dict)]

    def save(
        self,
        kind: str,
        provider: str,
        account_id: str,
        month: str,
        records: list[dict],
    ) -> None:
        path = self.path(kind, provider, account_id, month)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "version": 1,
            "kind": kind,
            "provider": provider,
            "account_id": account_id,
            "month": month,
            "records": records,
        }
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(body, indent=2), encoding="utf-8")
        temporary.replace(path)


class DatasetStore:
    """Load a time range, filling complete months through the cache."""

    def __init__(self, cache: JsonCache, now: datetime) -> None:
        self.cache = cache
        self.now = now

    def costs(self, provider, start: datetime, end: datetime, *, refresh: bool = False) -> list[CostRecord]:
        return self._range(
            provider,
            start,
            end,
            kind="costs",
            refresh=refresh,
            fetch=provider.list_costs,
            decode=CostRecord.from_dict,
        )

    def line_item_costs(
        self,
        provider,
        start: datetime,
        end: datetime,
        *,
        refresh: bool = False,
    ) -> list[CostRecord]:
        return self._range(
            provider,
            start,
            end,
            kind="costs-by-line-item",
            refresh=refresh,
            fetch=provider.list_line_item_costs,
            decode=CostRecord.from_dict,
        )

    def usage(self, provider, start: datetime, end: datetime, *, refresh: bool = False) -> list[UsageRecord]:
        return self._range(
            provider,
            start,
            end,
            kind="usage",
            refresh=refresh,
            fetch=provider.list_usage,
            decode=UsageRecord.from_dict,
        )

    def _range(self, provider, start, end, *, kind, refresh, fetch, decode) -> list:
        collected = []
        current = month_label(self.now)
        for label in months_overlapping(start, end):
            month_start, month_end = month_bounds(label)
            cached = (
                None
                if refresh or label == current
                else self.cache.load(kind, provider.name, provider.account_id, label)
            )
            if cached is None:
                fresh = [
                    record
                    for record in fetch(month_start, month_end)
                    if month_start <= record.bucket_start < month_end
                ]
                self.cache.save(
                    kind,
                    provider.name,
                    provider.account_id,
                    label,
                    [_to_dict(record) for record in fresh],
                )
                records = fresh
            else:
                records = [decode(item) for item in cached]
            collected.extend(record for record in records if start <= record.bucket_start < end)
        return collected


def _to_dict(record) -> dict:
    from ai_org_insights.models import to_dict

    return to_dict(record)
