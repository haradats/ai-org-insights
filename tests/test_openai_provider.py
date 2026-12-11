from datetime import datetime, timezone

from ai_org_insights.errors import ProviderHttpError, UnsupportedCapability
from ai_org_insights.providers.openai import OpenAIProvider
from tests.fakes import FakeHttp

UTC = timezone.utc
START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 12, 1, tzinfo=UTC)


def _page(data, *, has_more=False, next_page=None, last_id=None):
    return {
        "object": "page",
        "data": data,
        "has_more": has_more,
        "next_page": next_page,
        "last_id": last_id,
    }


def test_costs_paginate_and_normalize():
    calls = {"pages": 0}

    def handler(call):
        assert call["headers"]["Authorization"] == "Bearer sk-demo-test"
        assert call["headers"]["OpenAI-Organization"] == "org-demo0001"
        assert call["url"].endswith("/v1/organization/costs")
        grouped = [value for key, value in call["params"] if key == "group_by"]
        assert grouped == ["project_id", "line_item", "user_id"]
        calls["pages"] += 1
        if calls["pages"] == 1:
            return _page(
                [
                    {
                        "object": "bucket",
                        "start_time": 1761955200,
                        "end_time": 1762041600,
                        "results": [
                            {
                                "object": "organization.costs.result",
                                "amount": {"value": 1.5, "currency": "usd"},
                                "project_id": "proj-demo-atlas",
                                "line_item": "gpt-4.1",
                                "user_id": "user-demo-ada",
                            },
                            {
                                "amount": {"value": 0, "currency": "usd"},
                                "project_id": "proj-demo-atlas",
                                "line_item": "gpt-4.1",
                            },
                        ],
                    }
                ],
                has_more=True,
                next_page="page-2",
            )
        assert ("page", "page-2") in call["params"]
        return _page([])

    provider = OpenAIProvider(
        org_id="org-demo0001",
        api_key="sk-demo-test",
        base_url="https://openai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_costs(START, END)
    assert len(records) == 1
    assert records[0].amount_usd == 1.5
    assert records[0].project_id == "proj-demo-atlas"
    assert records[0].user_id == "user-demo-ada"
    assert records[0].currency == "usd"
    assert calls["pages"] == 2


def test_costs_retry_without_user_grouping():
    def handler(call):
        grouped = [value for key, value in call["params"] if key == "group_by"]
        if "user_id" in grouped:
            return ProviderHttpError("HTTP 400 group_by user_id", status_code=400)
        return _page(
            [
                {
                    "start_time": 1761955200,
                    "results": [
                        {
                            "amount": {"value": "2.25", "currency": "usd"},
                            "project_id": "proj-demo-beacon",
                            "line_item": "gpt-4.1-mini",
                        }
                    ],
                }
            ]
        )

    provider = OpenAIProvider(
        org_id="org-demo0001",
        api_key="sk-demo-test",
        base_url="https://openai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_costs(START, END)
    assert records[0].amount_usd == 2.25
    assert records[0].user_id is None
    assert any("user_id" in note for note in provider.notices)


def test_usage_members_projects_keys_and_audit():
    routes = []

    def handler(call):
        routes.append(call["url"])
        if call["url"].endswith("/usage/completions"):
            return _page(
                [
                    {
                        "start_time": 1761955200,
                        "results": [
                            {
                                "input_tokens": 1000,
                                "output_tokens": 250,
                                "input_cached_tokens": 100,
                                "num_model_requests": 4,
                                "project_id": "proj-demo-atlas",
                                "user_id": "user-demo-ada",
                                "api_key_id": "key-demo-atlas-active",
                                "model": "gpt-4.1",
                            }
                        ],
                    }
                ]
            )
        if call["url"].endswith("/users") and "/projects/" not in call["url"]:
            return _page(
                [
                    {
                        "id": "user-demo-ada",
                        "email": "ada@example.com",
                        "name": "Ada Lovelace",
                        "role": "owner",
                    }
                ]
            )
        if call["url"].endswith("/projects"):
            return _page(
                [
                    {
                        "id": "proj-demo-atlas",
                        "name": "Atlas research",
                        "status": "active",
                        "created_at": 1761955200,
                    }
                ]
            )
        if call["url"].endswith("/projects/proj-demo-atlas/users"):
            return _page([{"id": "user-demo-ada", "email": "ada@example.com", "role": "member"}])
        if call["url"].endswith("/api_keys"):
            return _page(
                [
                    {
                        "id": "key-demo-atlas-active",
                        "name": "atlas-ci",
                        "redacted_value": "sk-demo...a11",
                        "created_at": 1761955200,
                        "last_used_at": 1764547200,
                        "owner": {
                            "type": "user",
                            "user": {"id": "user-demo-ada", "email": "ada@example.com"},
                        },
                    }
                ]
            )
        if call["url"].endswith("/admin_api_keys"):
            return _page([])
        if call["url"].endswith("/audit_logs"):
            assert ("actor_emails[]", "ada@example.com") in call["params"]
            return _page(
                [
                    {
                        "id": "audit-demo-1",
                        "type": "api_key.created",
                        "effective_at": 1761955200,
                        "actor": {
                            "type": "session",
                            "session": {"user": {"email": "ada@example.com"}},
                        },
                        "api_key.created": {"id": "key-demo-atlas-active", "name": "atlas-ci"},
                    }
                ]
            )
        if call["url"].endswith("/invites") and call["method"] == "GET":
            return _page(
                [
                    {
                        "id": "invite-demo-pending",
                        "email": "grace@example.com",
                        "role": "reader",
                        "status": "pending",
                        "invited_at": 1761955200,
                        "projects": [{"id": "proj-demo-atlas", "role": "member"}],
                    }
                ]
            )
        raise AssertionError(call["url"])

    provider = OpenAIProvider(
        org_id="org-demo0001",
        api_key="sk-demo-test",
        base_url="https://openai.test",
        http=FakeHttp(handler),
    )
    usage = provider.list_usage(START, END)
    assert usage[0].input_units == 1000
    assert usage[0].cached_input_units == 100
    assert usage[0].user_id == "user-demo-ada"
    assert provider.list_members()[0].email == "ada@example.com"
    assert provider.list_projects()[0].name == "Atlas research"
    assert provider.list_project_members("proj-demo-atlas")[0].role == "member"
    keys = provider.list_api_keys()
    assert keys[0].last_used_at is not None
    assert keys[0].owner_email == "ada@example.com"
    events = provider.list_audit_events(actor="ada@example.com", limit=10)
    assert events[0].action == "api_key.created"
    assert events[0].actor == "ada@example.com"
    assert provider.list_invites()[0].status == "pending"


def test_create_invite_and_missing_balance():
    def handler(call):
        assert call["method"] == "POST"
        assert call["json"]["email"] == "grace@example.com"
        assert call["json"]["projects"] == [{"id": "proj-demo-atlas", "role": "member"}]
        return {
            "id": "invite-demo-new",
            "email": "grace@example.com",
            "role": "reader",
            "status": "pending",
        }

    provider = OpenAIProvider(
        org_id="org-demo0001",
        api_key="sk-demo-test",
        base_url="https://openai.test",
        http=FakeHttp(handler),
    )
    invite = provider.create_invite(
        "grace@example.com",
        "reader",
        [{"id": "proj-demo-atlas", "role": "member"}],
    )
    assert invite.id == "invite-demo-new"
    try:
        provider.prepaid_balance()
    except UnsupportedCapability:
        pass
    else:
        raise AssertionError("expected unsupported balance")
