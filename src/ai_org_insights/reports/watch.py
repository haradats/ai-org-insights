"""Budget, spike, and stale-invite checks for cron.

Exit status is decided by the caller: 1 when any item has level ALERT, otherwise 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ai_org_insights.metadata import ProjectMetadataSource
from ai_org_insights.models import CostRecord, Invite
from ai_org_insights.reports.costs import project_spend
from ai_org_insights.timeutil import start_of_month


@dataclass
class WatchItem:
    level: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message}


@dataclass
class WatchReport:
    items: list[WatchItem]
    demo_budget_note: str | None = None

    @property
    def alerting(self) -> bool:
        return any(item.level == "ALERT" for item in self.items)


def evaluate_watch(
    records: list[CostRecord],
    invites: list[Invite],
    *,
    now: datetime,
    providers: list[str],
    budget_usd: float | None,
    provider_budgets: dict[str, float | None],
    spike_ratio: float,
    spike_min_usd: float,
    spike_window_days: int,
    pending_invite_days: int,
    metadata: ProjectMetadataSource,
    check_invites: bool = True,
    invite_support: dict[str, bool] | None = None,
) -> WatchReport:
    items: list[WatchItem] = []
    month_start = start_of_month(now)
    month_records = [record for record in records if month_start <= record.bucket_start < now]
    month = month_start.strftime("%Y-%m")
    spent = _sum(month_records)
    if budget_usd is not None:
        items.append(_budget_item("combined", month, spent, budget_usd))
    for provider in providers:
        limit = provider_budgets.get(provider)
        provider_spent = _sum(record for record in month_records if record.provider == provider)
        if limit is not None:
            items.append(_budget_item(provider, month, provider_spent, limit))
        items.extend(_project_budgets(month_records, provider, month, metadata))
    window = timedelta(days=spike_window_days)
    recent_start = (now - window).date()
    prior_start = (now - window - window).date()
    recent_end = now.date()
    items.extend(
        _spikes(
            records,
            providers=providers,
            recent_start=recent_start,
            recent_end=recent_end,
            prior_start=prior_start,
            prior_end=recent_start,
            ratio_limit=spike_ratio,
            min_usd=spike_min_usd,
            window_days=spike_window_days,
        )
    )
    if check_invites:
        items.extend(
            _invites(
                invites,
                now=now,
                pending_days=pending_invite_days,
                providers=providers,
                invite_support=invite_support or {},
            )
        )
    return WatchReport(items=items)


def _budget_item(scope: str, month: str, spent: float, limit: float) -> WatchItem:
    level = "ALERT" if spent >= limit else "OK"
    return WatchItem(
        level,
        "budget",
        f"{scope} month={month} spent={spent:.2f} limit={limit:.2f}",
    )


def _project_budgets(records, provider: str, month: str, metadata: ProjectMetadataSource) -> list[WatchItem]:
    items: list[WatchItem] = []
    for meta in metadata.records():
        if meta.provider != provider or meta.budget_usd is None:
            continue
        spent = project_spend(records, provider, meta.project_id)
        level = "ALERT" if spent >= meta.budget_usd else "OK"
        label = meta.name or meta.project_id
        items.append(
            WatchItem(
                level,
                "project_budget",
                f"{provider} {label} month={month} spent={spent:.2f} limit={meta.budget_usd:.2f}",
            )
        )
    return items


def _spikes(
    records: list[CostRecord],
    *,
    providers: list[str],
    recent_start,
    recent_end,
    prior_start,
    prior_end,
    ratio_limit: float,
    min_usd: float,
    window_days: int,
) -> list[WatchItem]:
    items: list[WatchItem] = []
    scopes = [*providers, "combined"]
    for scope in scopes:
        recent = _window_sum(records, scope, recent_start, recent_end)
        prior = _window_sum(records, scope, prior_start, prior_end)
        if prior <= 0:
            items.append(
                WatchItem(
                    "NOTE",
                    "spike",
                    f"{scope} window={window_days}d recent={recent:.2f} prior={prior:.2f} no prior baseline",
                )
            )
            continue
        ratio = recent / prior
        delta = recent - prior
        level = "ALERT" if ratio >= ratio_limit and delta >= min_usd else "OK"
        items.append(
            WatchItem(
                level,
                "spike",
                f"{scope} window={window_days}d recent={recent:.2f} prior={prior:.2f} "
                f"ratio={ratio:.2f} limit={ratio_limit:.2f}",
            )
        )
    return items


def _invites(
    invites: list[Invite],
    *,
    now: datetime,
    pending_days: int,
    providers: list[str],
    invite_support: dict[str, bool],
) -> list[WatchItem]:
    items: list[WatchItem] = []
    cutoff = now - timedelta(days=pending_days)
    for provider in providers:
        if not invite_support.get(provider, False):
            items.append(
                WatchItem(
                    "NOTE",
                    "invites",
                    f"{provider} invites are not exposed by this provider",
                )
            )
            continue
        stale = [
            invite
            for invite in invites
            if invite.provider == provider
            and invite.status == "pending"
            and invite.invited_at is not None
            and invite.invited_at <= cutoff
        ]
        if stale:
            emails = ", ".join(sorted(invite.email for invite in stale))
            items.append(
                WatchItem(
                    "ALERT",
                    "pending_invite",
                    f"{provider} pending invites older than {pending_days}d: {emails}",
                )
            )
        else:
            items.append(
                WatchItem(
                    "OK",
                    "pending_invite",
                    f"{provider} pending invites older than {pending_days}d: 0",
                )
            )
    return items


def _window_sum(records: list[CostRecord], scope: str, start, end) -> float:
    total = 0.0
    for record in records:
        if scope != "combined" and record.provider != scope:
            continue
        day = record.bucket_start.date()
        if start <= day < end:
            total += record.amount_usd
    return total


def _sum(records) -> float:
    return sum(record.amount_usd for record in records)
