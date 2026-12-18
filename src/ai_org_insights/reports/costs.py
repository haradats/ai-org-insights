"""Cost breakdown and monthly trend, per provider and combined."""

from __future__ import annotations

from dataclasses import dataclass, field

from ai_org_insights.metadata import ProjectMetadataSource
from ai_org_insights.models import CostRecord, ProjectMeta


@dataclass
class MoneyRow:
    key: str
    label: str
    amount_usd: float
    percent: float
    owner: str = ""
    project_id: str = ""


@dataclass
class ProviderCostReport:
    provider: str
    account_id: str
    month: str
    total_usd: float
    line_item_total_usd: float
    by_project: list[MoneyRow]
    by_line_item: list[MoneyRow]
    by_user: list[MoneyRow] | None
    by_api_key: list[MoneyRow]

    @property
    def difference_usd(self) -> float:
        """Line-item total minus the project total.

        Positive when the line-item query includes charges that have no project.
        """
        return self.line_item_total_usd - self.total_usd


@dataclass
class CombinedCostReport:
    month: str
    providers: list[ProviderCostReport]
    total_usd: float
    notices: list[str] = field(default_factory=list)


@dataclass
class TrendPoint:
    month: str
    by_provider: dict[str, float]
    combined_usd: float
    mom_percent: float | None


def summarize_costs(
    records: list[CostRecord],
    *,
    provider: str,
    account_id: str,
    month: str,
    metadata: ProjectMetadataSource,
    project_names: dict[str, str],
    user_labels: dict[str, str],
    top_n: int = 10,
    per_user_supported: bool = True,
    line_item_records: list[CostRecord] | None = None,
) -> ProviderCostReport:
    scoped = [record for record in records if record.provider == provider]
    total = sum(record.amount_usd for record in scoped)
    # Line items come from their own query when the caller has one. Slicing
    # the project rows hides charges that were never given a project.
    line_source = line_item_records if line_item_records is not None else records
    line_scoped = [record for record in line_source if record.provider == provider]
    line_total = sum(record.amount_usd for record in line_scoped)
    users_present = any(record.user_id for record in scoped)
    return ProviderCostReport(
        provider=provider,
        account_id=account_id,
        month=month,
        total_usd=total,
        line_item_total_usd=line_total,
        by_project=_group(
            scoped,
            total,
            key_fn=lambda record: record.project_id or "(none)",
            label_fn=lambda key: _project_label(provider, key, metadata, project_names),
            owner_fn=lambda key: _owner(provider, key, metadata),
            top_n=top_n,
        ),
        by_line_item=_group(
            line_scoped,
            line_total,
            key_fn=lambda record: record.line_item or "(none)",
            label_fn=lambda key: key,
            owner_fn=lambda key: "",
            top_n=top_n,
        ),
        by_user=(
            _group(
                scoped,
                total,
                key_fn=lambda record: record.user_id or "(unassigned)",
                label_fn=lambda key: user_labels.get(key, key),
                owner_fn=lambda key: "",
                top_n=top_n,
            )
            if per_user_supported or users_present
            else None
        ),
        by_api_key=_group(
            scoped,
            total,
            key_fn=lambda record: record.api_key_id or "(none)",
            label_fn=lambda key: key,
            owner_fn=lambda key: "",
            top_n=top_n,
        ),
    )


def combine(reports: list[ProviderCostReport], month: str) -> CombinedCostReport:
    return CombinedCostReport(
        month=month,
        providers=reports,
        total_usd=sum(report.total_usd for report in reports),
    )


def monthly_trend(records: list[CostRecord], months: list[str], providers: list[str]) -> list[TrendPoint]:
    totals: dict[tuple[str, str], float] = {}
    for record in records:
        label = record.bucket_start.strftime("%Y-%m")
        key = (label, record.provider)
        totals[key] = totals.get(key, 0.0) + record.amount_usd
    points: list[TrendPoint] = []
    previous: float | None = None
    for label in months:
        by_provider = {name: totals.get((label, name), 0.0) for name in providers}
        combined = sum(by_provider.values())
        mom = None
        if previous not in (None, 0):
            mom = (combined - previous) / previous * 100.0
        elif previous == 0 and combined == 0:
            mom = 0.0
        points.append(
            TrendPoint(
                month=label,
                by_provider=by_provider,
                combined_usd=combined,
                mom_percent=mom,
            )
        )
        previous = combined
    return points


def project_spend(records: list[CostRecord], provider: str, project_id: str) -> float:
    return sum(
        record.amount_usd
        for record in records
        if record.provider == provider and record.project_id == project_id
    )


def _group(records, total, *, key_fn, label_fn, owner_fn, top_n: int) -> list[MoneyRow]:
    buckets: dict[str, float] = {}
    for record in records:
        key = key_fn(record)
        buckets[key] = buckets.get(key, 0.0) + record.amount_usd
    ordered = sorted(buckets.items(), key=lambda item: (-item[1], item[0]))
    head = ordered[:top_n]
    rows = [
        MoneyRow(
            key=key,
            label=label_fn(key),
            amount_usd=amount,
            percent=(amount / total * 100.0) if total else 0.0,
            owner=owner_fn(key),
            project_id=key,
        )
        for key, amount in head
    ]
    if len(ordered) > top_n:
        rest = sum(amount for _, amount in ordered[top_n:])
        rows.append(
            MoneyRow(
                key="(others)",
                label="(others)",
                amount_usd=rest,
                percent=(rest / total * 100.0) if total else 0.0,
            )
        )
    return rows


def _project_label(
    provider: str,
    project_id: str,
    metadata: ProjectMetadataSource,
    names: dict[str, str],
) -> str:
    if project_id in {"(none)", "(others)"}:
        return project_id
    meta: ProjectMeta | None = metadata.lookup(provider, project_id)
    if meta and meta.name:
        return meta.name
    return names.get(project_id, project_id)


def _owner(provider: str, project_id: str, metadata: ProjectMetadataSource) -> str:
    meta = metadata.lookup(provider, project_id)
    if meta and meta.owner:
        return meta.owner
    return ""
