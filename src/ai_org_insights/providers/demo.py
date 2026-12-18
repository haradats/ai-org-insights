"""Offline providers backed by fictional data relative to the clock.

Every identifier here is invented. Nothing in this module is a real org,
team, email, or credential. ``AOI_NOW`` (or an injected clock) keeps the
sample month stable for docs and tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ai_org_insights.errors import UnsupportedCapability
from ai_org_insights.metadata import MemoryMetadata
from ai_org_insights.models import (
    ApiKey,
    AuditEvent,
    BalanceChange,
    CostRecord,
    Invite,
    Member,
    PrepaidBalance,
    Project,
    ProjectMeta,
    UsageRecord,
)
from ai_org_insights.providers.openai import CAPABILITIES as OPENAI_CAPABILITIES
from ai_org_insights.providers.xai import _NO_DIRECTORY
from ai_org_insights.providers.xai import CAPABILITIES as XAI_CAPABILITIES
from ai_org_insights.timeutil import UTC

OPENAI_ORG = "org-demo0001"
XAI_TEAM = "team-demo0001"
XAI_TEAM_NAME = "Demo research team"
PROJECT_ATLAS = "proj-demo-atlas"
PROJECT_BEACON = "proj-demo-beacon"
USER_ADA = "user-demo-ada"
USER_GRACE = "user-demo-grace"
EMAIL_ADA = "ada@example.com"
EMAIL_GRACE = "grace@example.com"
KEY_ATLAS_ACTIVE = "key-demo-atlas-active"
KEY_ATLAS_STALE = "key-demo-atlas-stale"
KEY_ATLAS_DISABLED = "key-demo-atlas-disabled"
KEY_BEACON = "key-demo-beacon-active"
KEY_ADMIN = "key-demo-admin"
KEY_XAI_SCOPED = "key-demo-xai-scoped"
KEY_XAI_WILD = "key-demo-xai-wild"
KEY_XAI_EXPIRED = "key-demo-xai-expired"
KEY_XAI_IDLE = "key-demo-xai-idle"

# December-shaped totals when `now` is 2026-12-11T12:00:00Z and history includes
# that month: OpenAI 360.00, xAI 40.00, combined 400.00. The last 7 days are
# three times the prior 7 days for OpenAI (315.00 / 105.00).
HISTORY_DAYS = 120


def demo_metadata() -> MemoryMetadata:
    return MemoryMetadata(
        [
            ProjectMeta("openai", PROJECT_ATLAS, "Atlas research", EMAIL_ADA, 200),
            ProjectMeta("openai", PROJECT_BEACON, "Beacon experiments", EMAIL_ADA, 80),
            ProjectMeta("xai", XAI_TEAM, XAI_TEAM_NAME, EMAIL_ADA, None),
        ]
    )


class _DemoBase:
    notices: list[str]

    def __init__(self, now: datetime) -> None:
        self.now = now.astimezone(UTC)
        self.notices = []
        self.world = build_world(self.now)

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities()


class DemoOpenAI(_DemoBase):
    name = "openai"
    account_id = OPENAI_ORG
    display_name = OPENAI_ORG

    def capabilities(self) -> set[str]:
        return set(OPENAI_CAPABILITIES)

    def list_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        return _in_range(self.world.costs, "openai", start, end)

    def list_line_item_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        attributed = _in_range(self.world.costs, "openai", start, end)
        extra = _in_range(self.world.unattributed_costs, "openai", start, end)
        return attributed + extra

    def list_usage(self, start: datetime, end: datetime) -> list[UsageRecord]:
        return _in_range(self.world.usage, "openai", start, end)

    def list_members(self) -> list[Member]:
        return [member for member in self.world.members if member.provider == "openai"]

    def list_projects(self) -> list[Project]:
        return [project for project in self.world.projects if project.provider == "openai"]

    def list_project_members(self, project_id: str) -> list[Member]:
        return list(self.world.project_members.get(project_id, []))

    def list_api_keys(self) -> list[ApiKey]:
        return [key for key in self.world.keys if key.provider == "openai"]

    def list_audit_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        actor: str | None = None,
        project_id: str | None = None,
    ) -> list[AuditEvent]:
        return _filter_audit(
            self.world.audits,
            "openai",
            since=since,
            until=until,
            limit=limit,
            actor=actor,
            project_id=project_id,
        )

    def list_invites(self) -> list[Invite]:
        return [invite for invite in self.world.invites if invite.provider == "openai"]

    def create_invite(
        self,
        email: str,
        role: str,
        projects: list[dict[str, str]] | None = None,
    ) -> Invite:
        return Invite(
            provider=self.name,
            account_id=self.account_id,
            id="invite-demo-new",
            email=email,
            role=role,
            status="pending",
            invited_at=self.now,
            project_ids=[item["id"] for item in projects or [] if item.get("id")],
        )

    def prepaid_balance(self) -> PrepaidBalance:
        raise UnsupportedCapability(
            self.name,
            "prepaid_balance",
            "the organization admin API exposes usage costs, not a prepaid credit balance",
        )


class DemoXAI(_DemoBase):
    name = "xai"
    account_id = XAI_TEAM
    display_name = XAI_TEAM_NAME

    def capabilities(self) -> set[str]:
        return set(XAI_CAPABILITIES)

    def list_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        return _in_range(self.world.costs, "xai", start, end)

    def list_line_item_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        return self.list_costs(start, end)

    def list_usage(self, start: datetime, end: datetime) -> list[UsageRecord]:
        return _in_range(self.world.usage, "xai", start, end)

    def list_members(self) -> list[Member]:
        raise UnsupportedCapability(self.name, "members", _NO_DIRECTORY)

    def list_projects(self) -> list[Project]:
        return [project for project in self.world.projects if project.provider == "xai"]

    def list_project_members(self, project_id: str) -> list[Member]:
        raise UnsupportedCapability(self.name, "project_members", _NO_DIRECTORY)

    def list_api_keys(self) -> list[ApiKey]:
        return [key for key in self.world.keys if key.provider == "xai"]

    def list_audit_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        actor: str | None = None,
        project_id: str | None = None,
    ) -> list[AuditEvent]:
        return _filter_audit(
            self.world.audits,
            "xai",
            since=since,
            until=until,
            limit=limit,
            actor=actor,
            project_id=project_id,
        )

    def list_invites(self) -> list[Invite]:
        raise UnsupportedCapability(self.name, "invites", _NO_DIRECTORY)

    def create_invite(
        self,
        email: str,
        role: str,
        projects: list[dict[str, str]] | None = None,
    ) -> Invite:
        del email, role, projects
        raise UnsupportedCapability(self.name, "invites", _NO_DIRECTORY)

    def prepaid_balance(self) -> PrepaidBalance:
        return self.world.balance


class DemoWorld:
    def __init__(
        self,
        costs: list[CostRecord],
        usage: list[UsageRecord],
        members: list[Member],
        projects: list[Project],
        project_members: dict[str, list[Member]],
        keys: list[ApiKey],
        audits: list[AuditEvent],
        invites: list[Invite],
        balance: PrepaidBalance,
        unattributed_costs: list[CostRecord],
    ) -> None:
        self.costs = costs
        self.usage = usage
        self.members = members
        self.projects = projects
        self.project_members = project_members
        self.keys = keys
        self.audits = audits
        self.invites = invites
        self.balance = balance
        self.unattributed_costs = unattributed_costs


def build_world(now: datetime) -> DemoWorld:
    today = now.astimezone(UTC).date()
    costs: list[CostRecord] = []
    usage: list[UsageRecord] = []
    for offset in range(1, HISTORY_DAYS + 1):
        day = datetime.combine(today - timedelta(days=offset), datetime.min.time(), tzinfo=UTC)
        atlas = 40.0 if offset <= 7 else 10.0
        costs.append(_cost("openai", OPENAI_ORG, day, atlas, PROJECT_ATLAS, "gpt-4.1", None))
        costs.append(_cost("openai", OPENAI_ORG, day, 5.0, PROJECT_BEACON, "gpt-4.1-mini", None))
        costs.append(_cost("xai", XAI_TEAM, day, 3.0, XAI_TEAM, "Chat grok-4", KEY_XAI_SCOPED))
        costs.append(_cost("xai", XAI_TEAM, day, 1.0, XAI_TEAM, "Chat grok-4", KEY_XAI_WILD))
        usage.extend(
            [
                UsageRecord(
                    "openai",
                    OPENAI_ORG,
                    day,
                    PROJECT_ATLAS,
                    USER_ADA,
                    KEY_ATLAS_ACTIVE,
                    "gpt-4.1",
                    input_units=700,
                    output_units=140,
                    requests=4,
                ),
                UsageRecord(
                    "openai",
                    OPENAI_ORG,
                    day,
                    PROJECT_ATLAS,
                    USER_GRACE,
                    KEY_ATLAS_ACTIVE,
                    "gpt-4.1",
                    input_units=300,
                    output_units=60,
                    requests=1,
                ),
                UsageRecord(
                    "openai",
                    OPENAI_ORG,
                    day,
                    PROJECT_BEACON,
                    USER_ADA,
                    KEY_BEACON,
                    "gpt-4.1-mini",
                    input_units=200,
                    output_units=40,
                    requests=2,
                ),
                UsageRecord(
                    "xai",
                    XAI_TEAM,
                    day,
                    XAI_TEAM,
                    None,
                    KEY_XAI_SCOPED,
                    "Chat grok-4",
                    "Prompt text tokens",
                    input_units=500,
                    requests=3,
                ),
                UsageRecord(
                    "xai",
                    XAI_TEAM,
                    day,
                    XAI_TEAM,
                    None,
                    KEY_XAI_SCOPED,
                    "Chat grok-4",
                    "Completion text tokens",
                    output_units=80,
                ),
                UsageRecord(
                    "xai",
                    XAI_TEAM,
                    day,
                    XAI_TEAM,
                    None,
                    KEY_XAI_SCOPED,
                    "Chat grok-4",
                    "Cached prompt text tokens",
                    cached_input_units=50,
                ),
                UsageRecord(
                    "xai",
                    XAI_TEAM,
                    day,
                    XAI_TEAM,
                    None,
                    KEY_XAI_WILD,
                    "Chat grok-4",
                    "Prompt text tokens",
                    input_units=40,
                    requests=1,
                ),
            ]
        )
    ada = Member("openai", OPENAI_ORG, USER_ADA, EMAIL_ADA, "Ada Lovelace", "owner")
    grace = Member("openai", OPENAI_ORG, USER_GRACE, EMAIL_GRACE, "Grace Hopper", "reader")
    projects = [
        Project("openai", OPENAI_ORG, PROJECT_ATLAS, "Atlas research", "active", now - timedelta(days=200)),
        Project(
            "openai",
            OPENAI_ORG,
            PROJECT_BEACON,
            "Beacon experiments",
            "active",
            now - timedelta(days=100),
        ),
        Project("xai", XAI_TEAM, XAI_TEAM, XAI_TEAM_NAME, "team", now - timedelta(days=400)),
    ]
    project_members = {
        PROJECT_ATLAS: [
            Member("openai", OPENAI_ORG, USER_ADA, EMAIL_ADA, "Ada Lovelace", "member", PROJECT_ATLAS),
            Member("openai", OPENAI_ORG, USER_GRACE, EMAIL_GRACE, "Grace Hopper", "member", PROJECT_ATLAS),
        ],
        PROJECT_BEACON: [
            Member("openai", OPENAI_ORG, USER_ADA, EMAIL_ADA, "Ada Lovelace", "owner", PROJECT_BEACON),
        ],
    }
    keys = [
        ApiKey(
            "openai",
            OPENAI_ORG,
            KEY_ATLAS_ACTIVE,
            "atlas-ci",
            "sk-demo...a11",
            PROJECT_ATLAS,
            USER_ADA,
            EMAIL_ADA,
            now - timedelta(days=30),
            now - timedelta(days=1),
            scope="project",
        ),
        ApiKey(
            "openai",
            OPENAI_ORG,
            KEY_ATLAS_STALE,
            "atlas-old-batch",
            "sk-demo...0ld",
            PROJECT_ATLAS,
            USER_GRACE,
            EMAIL_GRACE,
            now - timedelta(days=200),
            now - timedelta(days=120),
            scope="project",
        ),
        ApiKey(
            "openai",
            OPENAI_ORG,
            KEY_ATLAS_DISABLED,
            "atlas-retired",
            "sk-demo...off",
            PROJECT_ATLAS,
            USER_ADA,
            EMAIL_ADA,
            now - timedelta(days=40),
            now - timedelta(days=20),
            disabled=True,
            scope="project",
        ),
        ApiKey(
            "openai",
            OPENAI_ORG,
            KEY_BEACON,
            "beacon-lab",
            "sk-demo...b22",
            PROJECT_BEACON,
            USER_ADA,
            EMAIL_ADA,
            now - timedelta(days=15),
            now - timedelta(days=1),
            scope="project",
        ),
        ApiKey(
            "openai",
            OPENAI_ORG,
            KEY_ADMIN,
            "org-admin",
            "sk-demo...adm",
            None,
            USER_ADA,
            EMAIL_ADA,
            now - timedelta(days=300),
            now - timedelta(days=1),
            scope="organization",
        ),
        ApiKey(
            "xai",
            XAI_TEAM,
            KEY_XAI_SCOPED,
            "chat-only",
            "xai-demo...chat",
            XAI_TEAM,
            "user-demo-ada",
            created_at=now - timedelta(days=45),
            acls=["api-key:endpoint:chat", "api-key:model:grok-4"],
            scope="team",
            qps="5",
            qpm="100",
        ),
        ApiKey(
            "xai",
            XAI_TEAM,
            KEY_XAI_WILD,
            "wildcard",
            "xai-demo...wild",
            XAI_TEAM,
            "user-demo-ada",
            created_at=now - timedelta(days=40),
            acls=["api-key:endpoint:*", "api-key:model:*"],
            scope="team",
        ),
        ApiKey(
            "xai",
            XAI_TEAM,
            KEY_XAI_EXPIRED,
            "expired-job",
            "xai-demo...exp",
            XAI_TEAM,
            "user-demo-grace",
            created_at=now - timedelta(days=60),
            expires_at=now - timedelta(days=1),
            acls=["api-key:endpoint:image"],
            scope="team",
        ),
        ApiKey(
            "xai",
            XAI_TEAM,
            KEY_XAI_IDLE,
            "idle-embed",
            "xai-demo...idle",
            XAI_TEAM,
            "user-demo-grace",
            created_at=now - timedelta(days=120),
            acls=["api-key:endpoint:embed"],
            scope="team",
        ),
    ]
    audits = [
        AuditEvent(
            "openai",
            OPENAI_ORG,
            "audit-demo-key",
            now - timedelta(days=100),
            EMAIL_ADA,
            "api_key.created",
            "api_key.created atlas-old-batch",
            PROJECT_ATLAS,
        ),
        AuditEvent(
            "openai",
            OPENAI_ORG,
            "audit-demo-invite",
            now - timedelta(days=12),
            EMAIL_ADA,
            "invite.sent",
            "invite.sent grace@example.com",
            PROJECT_ATLAS,
        ),
        AuditEvent(
            "xai",
            XAI_TEAM,
            "audit-demo-xai-key",
            now - timedelta(days=20),
            EMAIL_ADA,
            "API key 'wildcard' was created",
            "API key 'wildcard' was created",
        ),
    ]
    invites = [
        Invite(
            "openai",
            OPENAI_ORG,
            "invite-demo-pending",
            EMAIL_GRACE,
            "reader",
            "pending",
            now - timedelta(days=12),
            now + timedelta(days=18),
            [PROJECT_ATLAS],
        ),
        Invite(
            "openai",
            OPENAI_ORG,
            "invite-demo-accepted",
            EMAIL_ADA,
            "owner",
            "accepted",
            now - timedelta(days=40),
            project_ids=[PROJECT_ATLAS, PROJECT_BEACON],
        ),
    ]
    balance = PrepaidBalance(
        provider="xai",
        account_id=XAI_TEAM,
        remaining_usd=42.50,
        raw_total_cents="-4250",
        changes=[
            BalanceChange(now - timedelta(days=30), "PURCHASE", "SUCCEEDED", 10.0),
        ],
        soft_limit_usd=200.0,
        effective_limit_usd=200.0,
    )
    # A charge with no project. It is in the line-item total and absent from
    # the project total, so the December demo shows a 15.00 gap.
    unattributed = [
        CostRecord(
            provider="openai",
            account_id=OPENAI_ORG,
            bucket_start=datetime(2026, 12, 5, tzinfo=UTC),
            amount_usd=15.0,
            currency="usd",
            line_item="batch api, storage",
        )
    ]
    return DemoWorld(
        costs,
        usage,
        [ada, grace],
        projects,
        project_members,
        keys,
        audits,
        invites,
        balance,
        unattributed,
    )


def _cost(
    provider: str,
    account: str,
    day: datetime,
    amount: float,
    project_id: str,
    line_item: str,
    api_key_id: str | None,
) -> CostRecord:
    return CostRecord(
        provider=provider,
        account_id=account,
        bucket_start=day,
        amount_usd=amount,
        project_id=project_id,
        line_item=line_item,
        api_key_id=api_key_id,
    )


def _in_range(records, provider: str, start: datetime, end: datetime):
    return [
        record for record in records if record.provider == provider and start <= record.bucket_start < end
    ]


def _filter_audit(
    events: list[AuditEvent],
    provider: str,
    *,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    actor: str | None,
    project_id: str | None,
) -> list[AuditEvent]:
    matched: list[AuditEvent] = []
    ordered = sorted(
        (event for event in events if event.provider == provider),
        key=lambda event: event.occurred_at or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )
    for event in ordered:
        when = event.occurred_at
        if since and when and when < since:
            continue
        if until and when and when >= until:
            continue
        if actor and actor.lower() not in (event.actor or "").lower():
            if actor.lower() not in (event.description or "").lower():
                continue
        if project_id and event.project_id != project_id:
            continue
        matched.append(event)
        if len(matched) >= limit:
            break
    return matched
