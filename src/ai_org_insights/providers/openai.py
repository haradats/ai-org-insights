"""OpenAI organization admin API.

Checked against the Administration reference at developers.openai.com
(the platform.openai.com API reference now redirects to that overview):

- GET /v1/organization/costs
- GET /v1/organization/usage/completions
- GET /v1/organization/users
- GET /v1/organization/projects
- GET /v1/organization/projects/{id}/users
- GET /v1/organization/projects/{id}/service_accounts
- GET /v1/organization/projects/{id}/api_keys
- GET /v1/organization/admin_api_keys
- GET /v1/organization/audit_logs
- GET/POST /v1/organization/invites

Costs for the project breakdown group by project_id, line_item, user_id,
and api_key_id. Combining user_id with project_id can still return HTTP 400,
so the client drops api_key_id and then user_id and retries. A second query
groups by line_item only, so charges with no project stay in that total.
Completions ``input_tokens`` include cached and cache-write tokens; this
client stores the uncached portion.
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
    CostRecord,
    Invite,
    Member,
    PrepaidBalance,
    Project,
    UsageRecord,
)
from ai_org_insights.providers._parsing import as_bool, find_email, float_or_zero
from ai_org_insights.timeutil import parse_datetime

CAPABILITIES = {
    "costs",
    "usage",
    "usage_by_user",
    "costs_by_project",
    "members",
    "projects",
    "project_members",
    "api_keys",
    "api_key_last_used",
    "api_key_expiry",
    "audit",
    "invites",
}


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        *,
        org_id: str,
        api_key: str,
        base_url: str = "https://api.openai.com",
        http: HttpClient | None = None,
    ) -> None:
        self.account_id = org_id
        self.display_name = org_id
        self._credential = api_key
        self.base_url = base_url.rstrip("/")
        self.http = http or HttpClient()
        self.notices: list[str] = []

    def capabilities(self) -> set[str]:
        return set(CAPABILITIES)

    def supports(self, capability: str) -> bool:
        return capability in CAPABILITIES

    def list_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        # user_id combined with project_id, and api_key_id, are valid group_by
        # values but some orgs and ranges reject the combination with HTTP 400.
        groupings = [
            ["project_id", "line_item", "user_id", "api_key_id"],
            ["project_id", "line_item", "user_id"],
            ["project_id", "line_item"],
        ]
        pages: list[dict[str, Any]] | None = None
        for index, group_by in enumerate(groupings):
            try:
                pages = self._cost_pages(start, end, group_by)
                break
            except ProviderHttpError as exc:
                if exc.status_code != 400 or index == len(groupings) - 1:
                    raise
                self._note(
                    "costs: group_by=" + ",".join(group_by) + " was rejected; retrying with fewer fields"
                )
        if pages is None:
            return []
        return self._cost_records(pages)

    def list_line_item_costs(self, start: datetime, end: datetime) -> list[CostRecord]:
        # Grouping by line_item alone keeps charges that have no project_id.
        # Those rows disappear from a project_id grouping, so the two totals
        # are fetched separately and compared.
        return self._cost_records(self._cost_pages(start, end, ["line_item"]))

    def list_usage(self, start: datetime, end: datetime) -> list[UsageRecord]:
        buckets = self._usage_pages(start, end)
        records: list[UsageRecord] = []
        for bucket in buckets:
            bucket_start = parse_datetime(bucket.get("start_time"))
            if bucket_start is None:
                continue
            for result in bucket.get("results") or []:
                if not isinstance(result, dict):
                    continue
                cached = float_or_zero(result.get("input_cached_tokens"))
                record = UsageRecord(
                    provider=self.name,
                    account_id=self.account_id,
                    bucket_start=bucket_start,
                    project_id=_opt(result.get("project_id")),
                    user_id=_opt(result.get("user_id")),
                    api_key_id=_opt(result.get("api_key_id")),
                    model=_opt(result.get("model")),
                    input_units=_uncached_input_tokens(result),
                    cached_input_units=cached,
                    output_units=float_or_zero(result.get("output_tokens")),
                    requests=float_or_zero(result.get("num_model_requests")),
                )
                if record.input_units or record.cached_input_units or record.output_units or record.requests:
                    records.append(record)
        return records

    def list_members(self) -> list[Member]:
        return [self._member(item, project_id=None) for item in self._cursor("v1/organization/users")]

    def list_projects(self) -> list[Project]:
        projects: list[Project] = []
        # Archived projects are omitted unless include_archived is set.
        for item in self._cursor(
            "v1/organization/projects",
            [("include_archived", "true")],
        ):
            archived = parse_datetime(item.get("archived_at"))
            status = _opt(item.get("status"))
            if archived is not None and not status:
                status = "archived"
            projects.append(
                Project(
                    provider=self.name,
                    account_id=self.account_id,
                    id=str(item.get("id")),
                    name=str(item.get("name") or item.get("id")),
                    status=status,
                    created_at=parse_datetime(item.get("created_at")),
                )
            )
        return projects

    def list_project_members(self, project_id: str) -> list[Member]:
        quoted = quote(project_id, safe="")
        members = [
            self._member(item, project_id=project_id)
            for item in self._cursor(f"v1/organization/projects/{quoted}/users")
        ]
        try:
            accounts = self._cursor(f"v1/organization/projects/{quoted}/service_accounts")
        except ProviderHttpError as exc:
            if exc.status_code in {401, 403, 404}:
                self._note(f"project members: service accounts skipped for {project_id} ({exc.status_code})")
                return members
            raise
        for item in accounts:
            members.append(
                Member(
                    provider=self.name,
                    account_id=self.account_id,
                    id=str(item.get("id")),
                    name=_opt(item.get("name")),
                    role=_opt(item.get("role")),
                    project_id=project_id,
                )
            )
        return members

    def list_api_keys(self) -> list[ApiKey]:
        keys: list[ApiKey] = []
        for project in self.list_projects():
            if project.status == "archived":
                continue
            path = f"v1/organization/projects/{quote(project.id, safe='')}/api_keys"
            try:
                rows = self._cursor(path)
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                if status in {401, 403, 404}:
                    self._note(f"api keys: skipped {project.id} ({status})")
                    continue
                raise
            for item in rows:
                keys.append(self._parse_key(item, project_id=project.id, scope="project"))
        try:
            admin_rows = self._cursor("v1/organization/admin_api_keys")
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if status in {401, 403, 404}:
                self._note("api keys: organization admin keys are not available to this credential")
            else:
                raise
        else:
            for item in admin_rows:
                keys.append(self._parse_key(item, project_id=None, scope="organization"))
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
        params: list[tuple[str, str]] = [("limit", str(min(max(limit, 1), 100)))]
        if actor:
            params.append(("actor_emails[]", actor))
        if project_id:
            params.append(("project_ids[]", project_id))
        if since:
            params.append(("effective_at[gte]", str(int(since.timestamp()))))
        if until:
            params.append(("effective_at[lt]", str(int(until.timestamp()))))
        events: list[AuditEvent] = []
        after: str | None = None
        pages = 0
        while len(events) < limit and pages < 20:
            page_params = list(params)
            if after:
                page_params.append(("after", after))
            payload = self._get("v1/organization/audit_logs", page_params)
            pages += 1
            rows = payload.get("data") or []
            if not isinstance(rows, list) or not rows:
                break
            oldest_on_page: datetime | None = None
            for item in rows:
                if not isinstance(item, dict):
                    continue
                event = self._audit(item)
                occurred = event.occurred_at
                if occurred is not None and (oldest_on_page is None or occurred < oldest_on_page):
                    oldest_on_page = occurred
                if since and occurred and occurred < since:
                    continue
                if until and occurred and occurred >= until:
                    continue
                if actor and event.actor and "@" in (event.actor or ""):
                    if actor.lower() not in event.actor.lower():
                        continue
                events.append(event)
                if len(events) >= limit:
                    break
            if not payload.get("has_more"):
                break
            last = rows[-1].get("id") if isinstance(rows[-1], dict) else None
            after = _opt(payload.get("last_id")) or _opt(last)
            if not after:
                break
            if since and oldest_on_page and oldest_on_page < since:
                break
        return events[:limit]

    def list_invites(self) -> list[Invite]:
        return [self._invite(item) for item in self._cursor("v1/organization/invites")]

    def create_invite(
        self,
        email: str,
        role: str,
        projects: list[dict[str, str]] | None = None,
    ) -> Invite:
        if role == "owner":
            self._note(
                "invites: an admin API key cannot create an invite with role=owner; the request is still sent"
            )
        body: dict[str, Any] = {"email": email, "role": role}
        if projects:
            body["projects"] = projects
        payload = self._post("v1/organization/invites", body)
        return self._invite(payload)

    def prepaid_balance(self) -> PrepaidBalance:
        raise UnsupportedCapability(
            self.name,
            "prepaid_balance",
            "the organization admin API exposes usage costs, not a prepaid credit balance",
        )

    def _cost_records(self, pages: list[dict[str, Any]]) -> list[CostRecord]:
        records: list[CostRecord] = []
        for bucket in pages:
            bucket_start = parse_datetime(bucket.get("start_time"))
            if bucket_start is None:
                continue
            for result in bucket.get("results") or []:
                if not isinstance(result, dict):
                    continue
                amount = result.get("amount") if isinstance(result.get("amount"), dict) else {}
                value = float_or_zero(amount.get("value"))
                if value == 0:
                    continue
                records.append(
                    CostRecord(
                        provider=self.name,
                        account_id=self.account_id,
                        bucket_start=bucket_start,
                        amount_usd=value,
                        currency=str(amount.get("currency") or "usd"),
                        project_id=_opt(result.get("project_id")),
                        user_id=_opt(result.get("user_id")),
                        line_item=_opt(result.get("line_item")),
                        api_key_id=_opt(result.get("api_key_id")),
                    )
                )
        return records

    def _cost_pages(
        self,
        start: datetime,
        end: datetime,
        group_by: list[str],
    ) -> list[dict[str, Any]]:
        days = max(1, int((end - start).total_seconds() // 86400))
        params = [
            ("start_time", str(int(start.timestamp()))),
            ("end_time", str(int(end.timestamp()))),
            ("bucket_width", "1d"),
            ("limit", str(min(days, 180))),
        ]
        for field in group_by:
            params.append(("group_by", field))
        return self._page_token("v1/organization/costs", params)

    def _usage_pages(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        days = max(1, int((end - start).total_seconds() // 86400))
        params = [
            ("start_time", str(int(start.timestamp()))),
            ("end_time", str(int(end.timestamp()))),
            ("bucket_width", "1d"),
            ("limit", str(min(days, 31))),
            ("group_by", "project_id"),
            ("group_by", "user_id"),
            ("group_by", "api_key_id"),
            ("group_by", "model"),
        ]
        return self._page_token("v1/organization/usage/completions", params)

    def _page_token(self, path: str, params: list[tuple[str, str]]) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        page: str | None = None
        seen: set[str] = set()
        while True:
            query = list(params)
            if page:
                query.append(("page", page))
            payload = self._get(path, query)
            rows = payload.get("data") or []
            if isinstance(rows, list):
                collected.extend(item for item in rows if isinstance(item, dict))
            if not payload.get("has_more"):
                break
            page = _opt(payload.get("next_page"))
            if not page or page in seen:
                break
            seen.add(page)
        return collected

    def _cursor(
        self,
        path: str,
        extra: list[tuple[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        after: str | None = None
        seen: set[str] = set()
        while True:
            params = [("limit", "100"), *(extra or [])]
            if after:
                params.append(("after", after))
            payload = self._get(path, params)
            rows = payload.get("data") or []
            if not isinstance(rows, list) or not rows:
                break
            dict_rows = [item for item in rows if isinstance(item, dict)]
            collected.extend(dict_rows)
            if not payload.get("has_more"):
                break
            after = _opt(payload.get("last_id")) or _opt(dict_rows[-1].get("id"))
            if not after or after in seen:
                break
            seen.add(after)
        return collected

    def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        payload = self.http.request_json(
            "GET",
            self._url(path),
            headers=self._headers(),
            params=params,
        )
        if not isinstance(payload, dict):
            return {"data": payload}
        return payload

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
            "OpenAI-Organization": self.account_id,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def _member(self, item: dict[str, Any], *, project_id: str | None) -> Member:
        return Member(
            provider=self.name,
            account_id=self.account_id,
            id=str(item.get("id")),
            email=_opt(item.get("email")),
            name=_opt(item.get("name")),
            role=_opt(item.get("role")),
            project_id=project_id,
        )

    def _parse_key(self, item: dict[str, Any], *, project_id: str | None, scope: str) -> ApiKey:
        owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
        nested = None
        for key in ("user", "service_account"):
            if isinstance(owner.get(key), dict):
                nested = owner[key]
                break
        owner_id = _opt((nested or {}).get("id")) or _opt(owner.get("id"))
        owner_email = _opt((nested or {}).get("email"))
        return ApiKey(
            provider=self.name,
            account_id=self.account_id,
            id=str(item.get("id")),
            name=_opt(item.get("name")),
            redacted=_opt(item.get("redacted_value") or item.get("redacted")),
            project_id=project_id,
            owner_id=owner_id,
            owner_email=owner_email,
            created_at=parse_datetime(item.get("created_at")),
            last_used_at=parse_datetime(item.get("last_used_at")),
            expires_at=parse_datetime(item.get("expires_at")),
            disabled=_key_disabled(item),
            scope=scope,
        )

    def _audit(self, item: dict[str, Any]) -> AuditEvent:
        action = _opt(item.get("type"))
        actor = item.get("actor") if isinstance(item.get("actor"), dict) else {}
        scoped = item.get("project") if isinstance(item.get("project"), dict) else {}
        project_id = _opt(scoped.get("id"))
        payload = item.get(action) if action and isinstance(item.get(action), dict) else None
        if project_id is None and isinstance(payload, dict):
            project_id = _opt(payload.get("project_id"))
        description = action
        if isinstance(payload, dict) and payload.get("name"):
            description = f"{action} {payload.get('name')}"
        return AuditEvent(
            provider=self.name,
            account_id=self.account_id,
            id=str(item.get("id")),
            occurred_at=parse_datetime(item.get("effective_at") or item.get("timestamp")),
            actor=find_email(actor) or _opt(actor.get("type")),
            action=action,
            description=description,
            project_id=project_id,
        )

    def _invite(self, item: dict[str, Any]) -> Invite:
        projects = item.get("projects") or []
        project_ids = []
        if isinstance(projects, list):
            for project in projects:
                if isinstance(project, dict) and project.get("id"):
                    project_ids.append(str(project["id"]))
        return Invite(
            provider=self.name,
            account_id=self.account_id,
            id=str(item.get("id")),
            email=str(item.get("email") or ""),
            role=str(item.get("role") or ""),
            status=str(item.get("status") or ""),
            invited_at=parse_datetime(item.get("created_at") or item.get("invited_at")),
            expires_at=parse_datetime(item.get("expires_at")),
            project_ids=project_ids,
        )

    def _note(self, message: str) -> None:
        if message not in self.notices:
            self.notices.append(message)


def _uncached_input_tokens(result: dict[str, Any]) -> float:
    """Completions ``input_tokens`` include cached and cache-write tokens."""
    if result.get("input_uncached_tokens") is not None:
        return float_or_zero(result.get("input_uncached_tokens"))
    inclusive = float_or_zero(result.get("input_tokens"))
    cached = float_or_zero(result.get("input_cached_tokens"))
    cache_write = float_or_zero(result.get("input_cache_write_tokens"))
    return max(0.0, inclusive - cached - cache_write)


def _key_disabled(item: dict[str, Any]) -> bool:
    """Inactive covers expired, disabled, and revoked keys.

    Expiry is left on ``expires_at`` so the inventory can say "expired"
    instead of "disabled". A revoked key has ``deleted_at``.
    """
    if as_bool(item.get("disabled")) or parse_datetime(item.get("deleted_at")) is not None:
        return True
    status = str(item.get("status") or "").strip().lower()
    if status == "inactive" and parse_datetime(item.get("expires_at")) is None:
        return True
    return False


def _opt(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
