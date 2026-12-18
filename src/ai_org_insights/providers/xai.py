"""xAI Management API client.

Base URL ``https://management-api.x.ai``. Authenticate with a management key
(not an inference key). The billing unit is a team: there is no project or
member directory, and usage is not grouped by user.

Verified against the Management API reference (November 2026):
- POST /v1/billing/teams/{team_id}/usage
- GET /v1/billing/teams/{team_id}/prepaid/balance
- GET /v1/billing/teams/{team_id}/postpaid/spending-limits
- GET /auth/teams/{teamId}/api-keys
- GET /audit/teams/{teamId}/events

The billing reference lists ``api_id`` as a group-by field. A live team
rejected that name and accepted ``api_key_id``, which is also the name in
the usage-explorer prose. This client sends ``api_key_id`` and, on HTTP 400,
retries with ``api_id``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from ai_org_insights.errors import ProviderHttpError, UnsupportedCapability
from ai_org_insights.http import HttpClient
from ai_org_insights.models import (
    ApiKey,
    AuditEvent,
    BalanceChange,
    CostRecord,
    Invite,
    Member,
    PrepaidBalance,
    Project,
    UsageRecord,
)
from ai_org_insights.providers._parsing import (
    as_bool,
    classify_unit,
    credit_cents_to_usd,
    pick,
    positive_cents_to_usd,
)
from ai_org_insights.timeutil import format_iso, format_xai_time, parse_datetime

CAPABILITIES = {
    "costs",
    "usage",
    "api_keys",
    "api_key_expiry",
    "api_key_acls",
    "audit",
    "prepaid_balance",
}

_NO_DIRECTORY = "the Management API bills a team, and does not list members, projects, or invites"


class XAIProvider:
    name = "xai"

    def __init__(
        self,
        *,
        team_id: str,
        api_key: str,
        team_name: str | None = None,
        base_url: str = "https://management-api.x.ai",
        http: HttpClient | None = None,
    ) -> None:
        self.account_id = team_id
        self.display_name = team_name or team_id
        self._credential = api_key
        self.base_url = base_url.rstrip("/")
        self.http = http or HttpClient()
        self.notices: list[str] = []

    def capabilities(self) -> set[str]:
        return set(CAPABILITIES)

    def supports(self, capability: str) -> bool:
        return capability in CAPABILITIES

    def list_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        series = self._analytics(
            start,
            end,
            value_name="usd",
            group_by=["description", "api_key_id"],
            fallback_group_by=["description", "api_id"],
        )
        return self._cost_records(series)

    def list_line_item_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        # description alone is the line-item total. A team that rejects that
        # grouping is retried with a key field, and the two totals then match.
        series = self._analytics(
            start,
            end,
            value_name="usd",
            group_by=["description"],
            fallback_group_by=["description", "api_key_id"],
        )
        return self._cost_records(series)

    def list_usage(self, start: datetime, end: datetime) -> list[UsageRecord]:
        unit_series = self._analytics(
            start,
            end,
            value_name="units",
            group_by=["unit_type", "description", "api_key_id"],
            fallback_group_by=["unit_type", "description", "api_id"],
        )
        merged: dict[tuple[str, str | None, str | None, str | None], UsageRecord] = {}
        for group, point_time, value in unit_series:
            if value == 0:
                continue
            model = group.get("description")
            api_key_id = group.get("api_id") or group.get("api_key_id")
            unit_type = group.get("unit_type")
            key = (point_time.isoformat(), model, api_key_id, unit_type)
            record = merged.get(key)
            if record is None:
                record = UsageRecord(
                    provider=self.name,
                    account_id=self.account_id,
                    bucket_start=point_time,
                    project_id=self.account_id,
                    api_key_id=api_key_id,
                    model=model,
                    unit_type=unit_type,
                )
                merged[key] = record
            kind = classify_unit(unit_type)
            if kind == "cached":
                record.cached_input_units += value
            elif kind == "reasoning":
                record.reasoning_units += value
            elif kind == "output":
                record.output_units += value
            elif kind == "input":
                record.input_units += value
            else:
                record.other_units += value
        request_series = self._analytics(
            start,
            end,
            value_name="transactions",
            group_by=["description", "api_key_id"],
            fallback_group_by=["description", "api_id"],
        )
        for group, point_time, value in request_series:
            if value == 0:
                continue
            model = group.get("description")
            api_key_id = group.get("api_id") or group.get("api_key_id")
            key = (point_time.isoformat(), model, api_key_id, None)
            record = merged.get(key)
            if record is None:
                record = UsageRecord(
                    provider=self.name,
                    account_id=self.account_id,
                    bucket_start=point_time,
                    project_id=self.account_id,
                    api_key_id=api_key_id,
                    model=model,
                    requests=value,
                )
                merged[key] = record
            else:
                record.requests += value
        return list(merged.values())

    def list_members(self) -> list[Member]:
        raise UnsupportedCapability(self.name, "members", _NO_DIRECTORY)

    def list_projects(self) -> list[Project]:
        return [
            Project(
                provider=self.name,
                account_id=self.account_id,
                id=self.account_id,
                name=self.display_name,
                status="team",
            )
        ]

    def list_project_members(self, project_id: str) -> list[Member]:
        raise UnsupportedCapability(self.name, "project_members", _NO_DIRECTORY)

    def list_api_keys(self) -> list[ApiKey]:
        keys: list[ApiKey] = []
        token: str | None = None
        seen: set[str] = set()
        for _ in range(50):
            params = [("pageSize", "100")]
            if token:
                params.append(("paginationToken", token))
            payload = self._get(f"auth/teams/{quote(self.account_id, safe='')}/api-keys", params)
            rows = payload.get("apiKeys") or payload.get("api_keys") or []
            if not isinstance(rows, list):
                break
            for item in rows:
                if isinstance(item, dict):
                    keys.append(self._parse_key(item))
            token = pick(payload, "paginationToken", "pagination_token")
            if not token or str(token) in seen:
                break
            seen.add(str(token))
        return keys

    def list_audit_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
        actor: str | None = None,
        project_id: str | None = None,
    ) -> list[AuditEvent]:
        del project_id  # audit events are team-scoped; there is no project filter
        events: list[AuditEvent] = []
        token: str | None = None
        seen: set[str] = set()
        for _ in range(50):
            if len(events) >= limit:
                break
            params = [
                ("pageSize", str(min(100, limit))),
                ("orderBy", "TIME_DESCENDING"),
            ]
            if since:
                params.append(("eventTimeFrom", format_iso(since) or ""))
            if until:
                params.append(("eventTimeTo", format_iso(until) or ""))
            if actor:
                params.append(("eventFilter.query", actor))
            if token:
                params.append(("pageToken", token))
            payload = self._get(f"audit/teams/{quote(self.account_id, safe='')}/events", params)
            rows = payload.get("events") or []
            if not isinstance(rows, list) or not rows:
                break
            for item in rows:
                if not isinstance(item, dict):
                    continue
                event = self._audit(item)
                if actor and event.actor and actor.lower() not in event.actor.lower():
                    if actor.lower() not in (event.description or "").lower():
                        continue
                events.append(event)
                if len(events) >= limit:
                    break
            token = pick(payload, "nextPageToken", "next_page_token")
            if not token or str(token) in seen:
                break
            seen.add(str(token))
        return events[:limit]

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
        payload = self._get(f"v1/billing/teams/{quote(self.account_id, safe='')}/prepaid/balance")
        total = payload.get("total") if isinstance(payload.get("total"), dict) else {}
        raw = pick(total, "val", "value")
        remaining = credit_cents_to_usd(str(raw)) if raw is not None else None
        changes: list[BalanceChange] = []
        for item in payload.get("changes") or []:
            if not isinstance(item, dict):
                continue
            amount = item.get("amount") if isinstance(item.get("amount"), dict) else {}
            amount_raw = pick(amount, "val", "value")
            changes.append(
                BalanceChange(
                    occurred_at=parse_datetime(pick(item, "createTime", "create_time")),
                    origin=pick(item, "changeOrigin", "change_origin"),
                    status=pick(item, "topupStatus", "topup_status"),
                    amount_usd=credit_cents_to_usd(str(amount_raw)) if amount_raw is not None else None,
                )
            )
        soft_limit, effective_limit = self._spending_limits()
        return PrepaidBalance(
            provider=self.name,
            account_id=self.account_id,
            remaining_usd=remaining,
            raw_total_cents=None if raw is None else str(raw),
            changes=changes,
            soft_limit_usd=soft_limit,
            effective_limit_usd=effective_limit,
        )

    def _cost_records(
        self,
        series: list[tuple[dict[str, str | None], datetime, float]],
    ) -> list[CostRecord]:
        records: list[CostRecord] = []
        for group, point_time, value in series:
            if value == 0:
                continue
            description = group.get("description")
            api_key_id = group.get("api_id") or group.get("api_key_id")
            records.append(
                CostRecord(
                    provider=self.name,
                    account_id=self.account_id,
                    bucket_start=point_time,
                    amount_usd=value,
                    currency="usd",
                    project_id=self.account_id,
                    line_item=description,
                    api_key_id=api_key_id,
                )
            )
        return records

    def _spending_limits(self) -> tuple[float | None, float | None]:
        path = f"v1/billing/teams/{quote(self.account_id, safe='')}/postpaid/spending-limits"
        try:
            payload = self._get(path)
        except ProviderHttpError as exc:
            self._note(f"billing: spending limits unavailable ({exc.status_code})")
            return None, None
        limits = payload.get("spendingLimits") or payload.get("spending_limits") or {}
        if not isinstance(limits, dict):
            return None, None
        soft = _cents_field(limits, "softSl", "soft_sl")
        effective = _cents_field(limits, "effectiveSl", "effective_sl")
        return soft, effective

    def _analytics(
        self,
        start: datetime,
        end: datetime,
        *,
        value_name: str,
        group_by: list[str],
        fallback_group_by: list[str],
    ) -> list[tuple[dict[str, str | None], datetime, float]]:
        try:
            payload = self._usage_request(start, end, value_name, group_by)
            fields = group_by
        except ProviderHttpError as exc:
            if exc.status_code != 400:
                raise
            self._note(
                f"usage: groupBy {', '.join(group_by)} was rejected; retried with "
                f"{', '.join(fallback_group_by)}"
            )
            payload = self._usage_request(start, end, value_name, fallback_group_by)
            fields = fallback_group_by
        if payload.get("limitReached") is True:
            self._note("usage: limitReached=true; shorten the range or group by fewer fields")
        points: list[tuple[dict[str, str | None], datetime, float]] = []
        for series in payload.get("timeSeries") or payload.get("time_series") or []:
            if not isinstance(series, dict):
                continue
            group_values = series.get("group") or []
            mapped: dict[str, str | None] = {}
            if isinstance(group_values, list):
                for index, field in enumerate(fields):
                    if index < len(group_values) and group_values[index] is not None:
                        mapped[field] = str(group_values[index])
                    else:
                        mapped[field] = None
            for point in series.get("dataPoints") or series.get("data_points") or []:
                if not isinstance(point, dict):
                    continue
                when = parse_datetime(point.get("timestamp"))
                values = point.get("values") or []
                if when is None or not isinstance(values, list) or not values:
                    continue
                try:
                    amount = float(values[0])
                except (TypeError, ValueError):
                    continue
                points.append((mapped, when, amount))
        return points

    def _usage_request(
        self,
        start: datetime,
        end: datetime,
        value_name: str,
        group_by: list[str],
    ) -> dict[str, Any]:
        body = {
            "analyticsRequest": {
                "timeRange": {
                    "startTime": format_xai_time(start),
                    "endTime": format_xai_time(end),
                    "timezone": "Etc/GMT",
                },
                "timeUnit": "TIME_UNIT_DAY",
                "values": [{"name": value_name, "aggregation": "AGGREGATION_SUM"}],
                "groupBy": group_by,
                "filters": [],
            }
        }
        payload = self._post(
            f"v1/billing/teams/{quote(self.account_id, safe='')}/usage",
            body,
        )
        return payload

    def _parse_key(self, item: dict[str, Any]) -> ApiKey:
        acls = pick(item, "aclStrings", "acl_strings", "acls") or []
        if isinstance(acls, str):
            acls = [acls]
        return ApiKey(
            provider=self.name,
            account_id=self.account_id,
            id=str(pick(item, "apiKeyId", "api_key_id", "id")),
            name=pick(item, "name"),
            redacted=pick(item, "redactedApiKey", "redacted_api_key"),
            project_id=self.account_id,
            owner_id=pick(item, "userId", "user_id"),
            created_at=parse_datetime(pick(item, "createTime", "create_time")),
            expires_at=parse_datetime(pick(item, "expireTime", "expire_time")),
            disabled=as_bool(pick(item, "disabled")),
            acls=[str(entry) for entry in acls],
            scope="team",
            qps=_num_str(pick(item, "qps")),
            qpm=_num_str(pick(item, "qpm")),
            tpm=_num_str(pick(item, "tpm")),
        )

    def _audit(self, item: dict[str, Any]) -> AuditEvent:
        user = item.get("user") if isinstance(item.get("user"), dict) else {}
        email = user.get("email")
        user_id = pick(user, "userId", "user_id")
        actor = email or user_id
        return AuditEvent(
            provider=self.name,
            account_id=self.account_id,
            id=str(pick(item, "eventId", "event_id", "id")),
            occurred_at=parse_datetime(pick(item, "eventTime", "event_time")),
            actor=None if actor is None else str(actor),
            action=_event_label(item),
            description=_event_label(item),
        )

    def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        payload = self.http.request_json(
            "GET",
            self._url(path),
            headers=self._headers(),
            params=params,
        )
        return payload if isinstance(payload, dict) else {}

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = self.http.request_json(
            "POST",
            self._url(path),
            headers=self._headers(),
            json_body=body,
        )
        return payload if isinstance(payload, dict) else {}

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._credential}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def _note(self, message: str) -> None:
        if message not in self.notices:
            self.notices.append(message)


def _cents_field(limits: dict[str, Any], *keys: str) -> float | None:
    raw = pick(limits, *keys)
    if isinstance(raw, dict):
        raw = pick(raw, "val", "value")
    if raw is None:
        return None
    return positive_cents_to_usd(str(raw))


_EVENT_TEXT_KEYS = (
    "description",
    "eventDescription",
    "event_description",
    "message",
    "summary",
    "action",
    "type",
    "eventType",
    "event_type",
    "name",
    "title",
    "operation",
    "method",
    "rpcName",
    "rpc_name",
)
_EVENT_SKIP_KEYS = {
    "eventTime",
    "event_time",
    "eventId",
    "event_id",
    "id",
    "user",
    "teamId",
    "team_id",
    "timestamp",
    "createTime",
    "create_time",
}


def _event_label(item: dict[str, Any]) -> str | None:
    """Text for the audit action column.

    The published example uses ``description``. Live team events left that
    field empty and set ``operation`` to ``OPERATION_CREATED``. A more specific
    field is preferred, and ``OPERATION_CREATED`` is used only when nothing
    else is present.
    """
    text = _first_event_text(item)
    if text:
        return text
    parts: list[str] = []
    for key, value in item.items():
        if key in _EVENT_SKIP_KEYS or key in _EVENT_TEXT_KEYS:
            continue
        rendered = _render_event_value(value)
        if rendered:
            parts.append(f"{key}: {rendered}")
        if len(parts) == 3:
            break
    if not parts:
        return None
    return "; ".join(parts)


def _first_event_text(item: dict[str, Any]) -> str | None:
    specific, generic = _event_texts(item)
    if specific:
        return specific
    for key in ("payload", "details", "data", "metadata", "event"):
        nested = item.get(key)
        if isinstance(nested, dict):
            found = _first_event_text(nested)
            if found and not _is_generic_operation(found):
                return found
    return generic


def _event_texts(item: dict[str, Any]) -> tuple[str | None, str | None]:
    specific: str | None = None
    generic: str | None = None
    for key in _EVENT_TEXT_KEYS:
        rendered = _render_event_value(item.get(key))
        if not rendered:
            continue
        if _is_generic_operation(rendered):
            generic = generic or rendered
            continue
        specific = rendered
        break
    return specific, generic


def _is_generic_operation(value: str) -> bool:
    return value.startswith("OPERATION_")


def _render_event_value(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        bits = []
        for key, inner in value.items():
            rendered = _render_event_value(inner)
            if rendered and key not in {"userId", "user_id", "email"}:
                bits.append(f"{key}={rendered}")
            if len(bits) == 3:
                break
        return ", ".join(bits) or None
    return None


def _num_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)
