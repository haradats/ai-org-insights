"""Provider contract. Live and demo backends both implement this."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ai_org_insights.models import (
    ApiKey,
    AuditEvent,
    CostRecord,
    Invite,
    Member,
    PrepaidBalance,
    Project,
    UsageRecord,
)


class Provider(Protocol):
    name: str
    account_id: str
    display_name: str
    notices: list[str]

    def capabilities(self) -> set[str]: ...

    def supports(self, capability: str) -> bool: ...

    def list_costs(self, start: datetime, end: datetime) -> list[CostRecord]: ...

    def list_line_item_costs(self, start: datetime, end: datetime) -> list[CostRecord]: ...

    def list_usage(self, start: datetime, end: datetime) -> list[UsageRecord]: ...

    def list_members(self) -> list[Member]: ...

    def list_projects(self) -> list[Project]: ...

    def list_project_members(self, project_id: str) -> list[Member]: ...

    def list_api_keys(self) -> list[ApiKey]: ...

    def list_audit_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        actor: str | None = None,
        project_id: str | None = None,
    ) -> list[AuditEvent]: ...

    def list_invites(self) -> list[Invite]: ...

    def create_invite(
        self,
        email: str,
        role: str,
        projects: list[dict[str, str]] | None = None,
    ) -> Invite: ...

    def prepaid_balance(self) -> PrepaidBalance: ...
