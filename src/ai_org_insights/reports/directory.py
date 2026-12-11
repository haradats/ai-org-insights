"""Find users and projects, and build an invite payload."""

from __future__ import annotations

from ai_org_insights.errors import AoiError
from ai_org_insights.models import Invite, Member, Project


def find_users(members: list[Member], invites: list[Invite], query: str) -> dict[str, list]:
    needle = query.strip().lower()
    if not needle:
        raise AoiError("find-user needs a name, email, or id")
    matched_members = [member for member in members if _matches_member(member, needle)]
    matched_invites = [
        invite for invite in invites if needle in invite.email.lower() or needle in invite.id.lower()
    ]
    return {"members": matched_members, "invites": matched_invites}


def find_projects(projects: list[Project], query: str) -> list[Project]:
    needle = query.strip().lower()
    if not needle:
        raise AoiError("find-project needs a name or id")
    return [project for project in projects if needle in project.id.lower() or needle in project.name.lower()]


def build_invite_payload(
    email: str,
    role: str,
    project_id: str | None,
    project_role: str,
) -> dict:
    cleaned = email.strip()
    if "@" not in cleaned or " " in cleaned:
        raise AoiError(f"invalid email: {email}")
    if role not in {"owner", "reader"}:
        raise AoiError("role must be owner or reader")
    if project_role not in {"owner", "member"}:
        raise AoiError("project role must be owner or member")
    payload: dict = {"email": cleaned, "role": role}
    if project_id:
        payload["projects"] = [{"id": project_id, "role": project_role}]
    return payload


def _matches_member(member: Member, needle: str) -> bool:
    haystack = " ".join(
        part.lower() for part in (member.id, member.email or "", member.name or "", member.role or "") if part
    )
    return needle in haystack
