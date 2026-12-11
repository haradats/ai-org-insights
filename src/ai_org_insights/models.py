"""Common records shared by every provider."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from ai_org_insights.timeutil import format_iso, parse_datetime


def _dump(value: Any) -> Any:
    if isinstance(value, datetime):
        return format_iso(value)
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump(item) for key, item in value.items()}
    return value


def to_dict(record: Any) -> dict[str, Any]:
    return _dump(asdict(record))


@dataclass
class CostRecord:
    provider: str
    account_id: str
    bucket_start: datetime
    amount_usd: float
    currency: str = "usd"
    project_id: str | None = None
    user_id: str | None = None
    line_item: str | None = None
    api_key_id: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CostRecord:
        start = parse_datetime(raw.get("bucket_start"))
        if start is None:
            raise ValueError("cost record is missing bucket_start")
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            bucket_start=start,
            amount_usd=float(raw.get("amount_usd") or 0),
            currency=str(raw.get("currency") or "usd"),
            project_id=raw.get("project_id"),
            user_id=raw.get("user_id"),
            line_item=raw.get("line_item"),
            api_key_id=raw.get("api_key_id"),
        )


@dataclass
class UsageRecord:
    provider: str
    account_id: str
    bucket_start: datetime
    project_id: str | None = None
    user_id: str | None = None
    api_key_id: str | None = None
    model: str | None = None
    unit_type: str | None = None
    input_units: float = 0
    cached_input_units: float = 0
    output_units: float = 0
    reasoning_units: float = 0
    other_units: float = 0
    requests: float = 0

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> UsageRecord:
        start = parse_datetime(raw.get("bucket_start"))
        if start is None:
            raise ValueError("usage record is missing bucket_start")
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            bucket_start=start,
            project_id=raw.get("project_id"),
            user_id=raw.get("user_id"),
            api_key_id=raw.get("api_key_id"),
            model=raw.get("model"),
            unit_type=raw.get("unit_type"),
            input_units=float(raw.get("input_units") or 0),
            cached_input_units=float(raw.get("cached_input_units") or 0),
            output_units=float(raw.get("output_units") or 0),
            reasoning_units=float(raw.get("reasoning_units") or 0),
            other_units=float(raw.get("other_units") or 0),
            requests=float(raw.get("requests") or 0),
        )


@dataclass
class Member:
    provider: str
    account_id: str
    id: str
    email: str | None = None
    name: str | None = None
    role: str | None = None
    project_id: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Member:
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            id=str(raw["id"]),
            email=raw.get("email"),
            name=raw.get("name"),
            role=raw.get("role"),
            project_id=raw.get("project_id"),
        )


@dataclass
class Project:
    provider: str
    account_id: str
    id: str
    name: str
    status: str | None = None
    created_at: datetime | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Project:
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            id=str(raw["id"]),
            name=str(raw.get("name") or raw["id"]),
            status=raw.get("status"),
            created_at=parse_datetime(raw.get("created_at")),
        )


@dataclass
class ApiKey:
    provider: str
    account_id: str
    id: str
    name: str | None = None
    redacted: str | None = None
    project_id: str | None = None
    owner_id: str | None = None
    owner_email: str | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    disabled: bool = False
    acls: list[str] = field(default_factory=list)
    scope: str = "project"
    qps: str | None = None
    qpm: str | None = None
    tpm: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ApiKey:
        acls = raw.get("acls") or []
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            id=str(raw["id"]),
            name=raw.get("name"),
            redacted=raw.get("redacted"),
            project_id=raw.get("project_id"),
            owner_id=raw.get("owner_id"),
            owner_email=raw.get("owner_email"),
            created_at=parse_datetime(raw.get("created_at")),
            last_used_at=parse_datetime(raw.get("last_used_at")),
            expires_at=parse_datetime(raw.get("expires_at")),
            disabled=bool(raw.get("disabled")),
            acls=[str(item) for item in acls],
            scope=str(raw.get("scope") or "project"),
            qps=_opt_str(raw.get("qps")),
            qpm=_opt_str(raw.get("qpm")),
            tpm=_opt_str(raw.get("tpm")),
        )


@dataclass
class AuditEvent:
    provider: str
    account_id: str
    id: str
    occurred_at: datetime | None = None
    actor: str | None = None
    action: str | None = None
    description: str | None = None
    project_id: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AuditEvent:
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            id=str(raw["id"]),
            occurred_at=parse_datetime(raw.get("occurred_at")),
            actor=raw.get("actor"),
            action=raw.get("action"),
            description=raw.get("description"),
            project_id=raw.get("project_id"),
        )


@dataclass
class Invite:
    provider: str
    account_id: str
    id: str
    email: str
    role: str
    status: str
    invited_at: datetime | None = None
    expires_at: datetime | None = None
    project_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Invite:
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            id=str(raw["id"]),
            email=str(raw.get("email") or ""),
            role=str(raw.get("role") or ""),
            status=str(raw.get("status") or ""),
            invited_at=parse_datetime(raw.get("invited_at")),
            expires_at=parse_datetime(raw.get("expires_at")),
            project_ids=[str(item) for item in (raw.get("project_ids") or [])],
        )


@dataclass
class BalanceChange:
    occurred_at: datetime | None
    origin: str | None
    status: str | None
    amount_usd: float | None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BalanceChange:
        amount = raw.get("amount_usd")
        return cls(
            occurred_at=parse_datetime(raw.get("occurred_at")),
            origin=raw.get("origin"),
            status=raw.get("status"),
            amount_usd=None if amount is None else float(amount),
        )


@dataclass
class PrepaidBalance:
    provider: str
    account_id: str
    remaining_usd: float | None
    raw_total_cents: str | None
    changes: list[BalanceChange] = field(default_factory=list)
    soft_limit_usd: float | None = None
    effective_limit_usd: float | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PrepaidBalance:
        remaining = raw.get("remaining_usd")
        soft = raw.get("soft_limit_usd")
        effective = raw.get("effective_limit_usd")
        return cls(
            provider=str(raw["provider"]),
            account_id=str(raw["account_id"]),
            remaining_usd=None if remaining is None else float(remaining),
            raw_total_cents=raw.get("raw_total_cents"),
            changes=[BalanceChange.from_dict(item) for item in raw.get("changes") or []],
            soft_limit_usd=None if soft is None else float(soft),
            effective_limit_usd=None if effective is None else float(effective),
        )


@dataclass
class ProjectMeta:
    provider: str
    project_id: str
    name: str | None = None
    owner: str | None = None
    budget_usd: float | None = None


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)
