"""Per-user (OpenAI) and per-model (xAI) usage summaries."""

from __future__ import annotations

from dataclasses import dataclass, field

from ai_org_insights.models import UsageRecord


@dataclass
class UsageRow:
    key: str
    label: str
    input_units: float = 0
    cached_input_units: float = 0
    output_units: float = 0
    reasoning_units: float = 0
    other_units: float = 0
    requests: float = 0
    projects: int = 0
    active_days: int = 0

    @property
    def total_units(self) -> float:
        return (
            self.input_units
            + self.cached_input_units
            + self.output_units
            + self.reasoning_units
            + self.other_units
        )


@dataclass
class UsageReport:
    provider: str
    account_id: str
    month: str
    grouped_by: str
    rows: list[UsageRow] = field(default_factory=list)


def summarize_usage(
    records: list[UsageRecord],
    *,
    provider: str,
    account_id: str,
    month: str,
    user_labels: dict[str, str],
    top_n: int = 20,
) -> UsageReport:
    scoped = [record for record in records if record.provider == provider]
    by_user = any(record.user_id for record in scoped)
    grouped_by = "user" if by_user else "model"
    buckets: dict[str, UsageRow] = {}
    projects: dict[str, set[str]] = {}
    days: dict[str, set[str]] = {}
    for record in scoped:
        if by_user:
            key = record.user_id or "(unassigned)"
            label = user_labels.get(key, key)
        else:
            key = record.model or "(none)"
            label = key
        row = buckets.get(key)
        if row is None:
            row = UsageRow(key=key, label=label)
            buckets[key] = row
            projects[key] = set()
            days[key] = set()
        row.input_units += record.input_units
        row.cached_input_units += record.cached_input_units
        row.output_units += record.output_units
        row.reasoning_units += record.reasoning_units
        row.other_units += record.other_units
        row.requests += record.requests
        if record.project_id:
            projects[key].add(record.project_id)
        days[key].add(record.bucket_start.date().isoformat())
    rows = list(buckets.values())
    for row in rows:
        row.projects = len(projects.get(row.key, ()))
        row.active_days = len(days.get(row.key, ()))
    rows.sort(key=lambda item: (-item.total_units, -item.requests, item.label))
    return UsageReport(
        provider=provider,
        account_id=account_id,
        month=month,
        grouped_by=grouped_by,
        rows=rows[:top_n],
    )
