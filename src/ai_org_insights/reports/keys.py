"""API key inventory: expired, unused, disabled, and over-broad keys."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ai_org_insights.models import ApiKey, UsageRecord

_WILDCARD_MARKERS = ("api-key:model:*", "api-key:endpoint:*")


@dataclass
class KeyFinding:
    provider: str
    key_id: str
    name: str
    issue: str
    detail: str


def inspect_keys(
    keys: list[ApiKey],
    usage: list[UsageRecord],
    *,
    now: datetime,
    unused_days: int = 90,
    expiring_days: int = 14,
) -> list[KeyFinding]:
    used_recently = _recent_key_ids(usage, now=now, unused_days=unused_days)
    usage_checked = bool(usage)
    findings: list[KeyFinding] = []
    cutoff = now - timedelta(days=unused_days)
    expiring_before = now + timedelta(days=expiring_days)
    for key in keys:
        name = key.name or key.redacted or key.id
        if key.disabled:
            findings.append(KeyFinding(key.provider, key.id, name, "disabled", "key is disabled"))
            continue
        if key.expires_at is not None and key.expires_at < now:
            findings.append(
                KeyFinding(
                    key.provider,
                    key.id,
                    name,
                    "expired",
                    f"expired {key.expires_at.date().isoformat()}",
                )
            )
            continue
        if key.expires_at is not None and key.expires_at <= expiring_before:
            findings.append(
                KeyFinding(
                    key.provider,
                    key.id,
                    name,
                    "expiring",
                    f"expires {key.expires_at.date().isoformat()}",
                )
            )
        if _over_broad(key):
            detail = "wildcard ACL" if key.acls else "organization-wide admin key"
            findings.append(KeyFinding(key.provider, key.id, name, "over_broad", detail))
        if _unused(key, cutoff=cutoff, used_recently=used_recently, usage_checked=usage_checked):
            findings.append(
                KeyFinding(
                    key.provider,
                    key.id,
                    name,
                    "unused",
                    f"no use in {unused_days} days",
                )
            )
    return findings


def _over_broad(key: ApiKey) -> bool:
    if key.scope == "organization":
        return True
    for acl in key.acls:
        if acl in _WILDCARD_MARKERS or acl.endswith(":*"):
            return True
    return False


def _unused(
    key: ApiKey,
    *,
    cutoff: datetime,
    used_recently: set[str],
    usage_checked: bool,
) -> bool:
    if key.last_used_at is not None:
        return key.last_used_at < cutoff
    if key.created_at is None or key.created_at >= cutoff:
        return False
    if not usage_checked:
        return False
    return key.id not in used_recently


def _recent_key_ids(usage: list[UsageRecord], *, now: datetime, unused_days: int) -> set[str]:
    cutoff = now - timedelta(days=unused_days)
    return {record.api_key_id for record in usage if record.api_key_id and record.bucket_start >= cutoff}
