from datetime import datetime, timezone

from ai_org_insights.errors import ProviderHttpError, UnsupportedCapability
from ai_org_insights.providers._parsing import credit_cents_to_usd, positive_cents_to_usd
from ai_org_insights.providers.xai import XAIProvider
from tests.fakes import FakeHttp

UTC = timezone.utc
START = datetime(2026, 10, 1, tzinfo=UTC)
END = datetime(2026, 10, 3, tzinfo=UTC)


def test_cents_conversion_matches_published_sign():
    assert credit_cents_to_usd("-1000") == 10
    assert credit_cents_to_usd("-4250") == 42.5
    assert positive_cents_to_usd("20000") == 200


def test_usage_request_shape_and_cost_parsing():
    def handler(call):
        if call["url"].endswith("/usage"):
            body = call["json"]["analyticsRequest"]
            assert body["timeRange"] == {
                "startTime": "2026-10-01 00:00:00",
                "endTime": "2026-10-03 00:00:00",
                "timezone": "Etc/GMT",
            }
            assert body["timeUnit"] == "TIME_UNIT_DAY"
            assert body["values"] == [{"name": "usd", "aggregation": "AGGREGATION_SUM"}]
            assert body["groupBy"] == ["description", "api_key_id"]
            assert body["filters"] == []
            assert call["headers"]["Authorization"] == "Bearer xai-demo-mgmt"
            return {
                "timeSeries": [
                    {
                        "group": ["Chat grok-4", "key-demo-xai-scoped"],
                        "dataPoints": [
                            {"timestamp": "2026-10-01T00:00:00Z", "values": [1.25]},
                            {"timestamp": "2026-10-02T00:00:00Z", "values": [0]},
                        ],
                    }
                ],
                "limitReached": False,
            }
        raise AssertionError(call["url"])

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        team_name="Demo research team",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_costs(START, END)
    assert len(records) == 1
    assert records[0].amount_usd == 1.25
    assert records[0].line_item == "Chat grok-4"
    assert records[0].api_key_id == "key-demo-xai-scoped"
    assert records[0].project_id == "team-demo0001"
    assert records[0].user_id is None


def test_group_by_falls_back_when_api_key_id_is_rejected():
    def handler(call):
        grouped = call["json"]["analyticsRequest"]["groupBy"]
        if "api_key_id" in grouped:
            return ProviderHttpError("HTTP 400 unknown field api_key_id", status_code=400)
        assert "api_id" in grouped
        return {
            "timeSeries": [
                {
                    "group": ["Chat grok-4", "key-demo-xai-scoped"],
                    "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [2]}],
                }
            ],
            "limitReached": False,
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_costs(START, END)
    assert records[0].api_key_id == "key-demo-xai-scoped"
    assert any("api_id" in note for note in provider.notices)


def test_line_item_costs_group_by_description_only():
    def handler(call):
        assert call["json"]["analyticsRequest"]["groupBy"] == ["description"]
        return {
            "timeSeries": [
                {
                    "group": ["batch storage"],
                    "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [4.5]}],
                }
            ],
            "limitReached": False,
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_line_item_costs(START, END)
    assert records[0].amount_usd == 4.5
    assert records[0].line_item == "batch storage"
    assert records[0].api_key_id is None


def test_line_item_costs_fall_back_to_key_grouping():
    def handler(call):
        grouped = call["json"]["analyticsRequest"]["groupBy"]
        if grouped == ["description"]:
            return ProviderHttpError("HTTP 400 groupBy description", status_code=400)
        assert grouped == ["description", "api_key_id"]
        return {
            "timeSeries": [
                {
                    "group": ["Chat grok-4", "key-demo-xai-scoped"],
                    "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [2]}],
                }
            ],
            "limitReached": False,
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_line_item_costs(START, END)
    assert records[0].api_key_id == "key-demo-xai-scoped"
    assert any("description" in note for note in provider.notices)


def test_token_usage_splits_unit_types():
    def handler(call):
        name = call["json"]["analyticsRequest"]["values"][0]["name"]
        if name == "units":
            return {
                "timeSeries": [
                    {
                        "group": ["Prompt text tokens", "Chat grok-4", "key-demo-xai-scoped"],
                        "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [500]}],
                    },
                    {
                        "group": ["Cached prompt text tokens", "Chat grok-4", "key-demo-xai-scoped"],
                        "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [50]}],
                    },
                    {
                        "group": ["Completion text tokens", "Chat grok-4", "key-demo-xai-scoped"],
                        "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [80]}],
                    },
                    {
                        "group": ["Reasoning text tokens", "Chat grok-4", "key-demo-xai-scoped"],
                        "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [10]}],
                    },
                ],
                "limitReached": True,
            }
        assert name == "transactions"
        return {
            "timeSeries": [
                {
                    "group": ["Chat grok-4", "key-demo-xai-scoped"],
                    "dataPoints": [{"timestamp": "2026-10-01T00:00:00Z", "values": [3]}],
                }
            ]
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    records = provider.list_usage(START, END)
    by_type = {record.unit_type: record for record in records}
    assert by_type["Prompt text tokens"].input_units == 500
    assert by_type["Cached prompt text tokens"].cached_input_units == 50
    assert by_type["Completion text tokens"].output_units == 80
    assert by_type["Reasoning text tokens"].reasoning_units == 10
    assert any(record.requests == 3 for record in records)
    assert any("limitReached" in note for note in provider.notices)


def test_keys_audit_balance_and_directory_gaps():
    def handler(call):
        if call["url"].endswith("/api-keys"):
            if not any(key == "paginationToken" for key, _value in call["params"]):
                return {
                    "apiKeys": [
                        {
                            "redactedApiKey": "xai-demo...wild",
                            "userId": "user-demo-ada",
                            "name": "wildcard",
                            "apiKeyId": "key-demo-xai-wild",
                            "teamId": "team-demo0001",
                            "disabled": "false",
                            "createTime": "2026-10-01T00:00:00Z",
                            "acl_strings": ["api-key:endpoint:*", "api-key:model:*"],
                        }
                    ],
                    "paginationToken": "next",
                }
            return {
                "apiKeys": [
                    {
                        "name": "expired-job",
                        "apiKeyId": "key-demo-xai-expired",
                        "expireTime": "2026-12-01T00:00:00Z",
                        "aclStrings": ["api-key:endpoint:image"],
                        "disabled": False,
                    }
                ]
            }
        if call["url"].endswith("/events"):
            assert ("eventTimeFrom", "2026-10-01T00:00:00+00:00") in call["params"]
            assert ("eventFilter.query", "ada@example.com") in call["params"]
            assert ("orderBy", "TIME_DESCENDING") in call["params"]
            return {
                "events": [
                    {
                        "eventTime": "2026-10-02T00:00:00Z",
                        "eventId": "audit-demo-xai",
                        "description": "API key 'wildcard' was created",
                        "user": {
                            "userId": "user-demo-ada",
                            "email": "ada@example.com",
                        },
                    }
                ],
                "nextPageToken": "",
            }
        if call["url"].endswith("/prepaid/balance"):
            return {
                "total": {"val": "-4250"},
                "changes": [
                    {
                        "changeOrigin": "PURCHASE",
                        "topupStatus": "SUCCEEDED",
                        "amount": {"val": "-1000"},
                        "createTime": "2026-10-01T00:00:00Z",
                    }
                ],
            }
        if call["url"].endswith("/postpaid/spending-limits"):
            return {"spendingLimits": {"softSl": {"val": "20000"}, "effectiveSl": {"val": "22500"}}}
        raise AssertionError(call["url"])

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    keys = provider.list_api_keys()
    assert [key.id for key in keys] == ["key-demo-xai-wild", "key-demo-xai-expired"]
    assert keys[0].acls == ["api-key:endpoint:*", "api-key:model:*"]
    assert keys[0].disabled is False
    events = provider.list_audit_events(
        since=START,
        actor="ada@example.com",
        limit=10,
    )
    assert events[0].actor == "ada@example.com"
    assert events[0].action == "API key 'wildcard' was created"
    balance = provider.prepaid_balance()
    assert balance.remaining_usd == 42.5
    assert balance.changes[0].amount_usd == 10
    assert balance.soft_limit_usd == 200
    assert balance.effective_limit_usd == 225
    assert provider.list_projects()[0].status == "team"
    for method in (provider.list_members, provider.list_invites):
        try:
            method()
        except UnsupportedCapability:
            continue
        raise AssertionError("expected unsupported directory call")


def test_audit_action_uses_other_fields_when_description_is_blank():
    def handler(call):
        return {
            "events": [
                {
                    "eventTime": "2026-12-12T00:57:34.199700Z",
                    "eventId": "audit-typed",
                    "description": "",
                    "eventType": "api_key.updated",
                    "user": {"email": "ada@example.com"},
                },
                {
                    "eventTime": "2026-12-12T00:41:33.688421Z",
                    "eventId": "audit-nested",
                    "user": {"email": "ada@example.com"},
                    "payload": {"resource": "management-key", "change": "billing read"},
                },
            ]
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    events = provider.list_audit_events(limit=10)
    by_id = {event.id: event for event in events}
    assert by_id["audit-typed"].action == "api_key.updated"
    assert "resource=management-key" in (by_id["audit-nested"].action or "")
    assert "change=billing read" in (by_id["audit-nested"].action or "")


def test_audit_prefers_specific_text_over_operation_created():
    def handler(call):
        assert ("orderBy", "TIME_DESCENDING") in call["params"]
        return {
            "events": [
                {
                    "eventTime": "2026-12-12T00:57:34Z",
                    "eventId": "audit-specific",
                    "operation": "OPERATION_CREATED",
                    "eventType": "api_key.created",
                    "user": {"email": "ada@example.com"},
                },
                {
                    "eventTime": "2026-12-11T12:14:32Z",
                    "eventId": "audit-generic-only",
                    "operation": "OPERATION_CREATED",
                    "user": {"email": "ada@example.com"},
                },
            ]
        }

    provider = XAIProvider(
        team_id="team-demo0001",
        api_key="xai-demo-mgmt",
        base_url="https://xai.test",
        http=FakeHttp(handler),
    )
    events = {event.id: event for event in provider.list_audit_events(limit=5)}
    assert events["audit-specific"].action == "api_key.created"
    assert events["audit-generic-only"].action == "OPERATION_CREATED"
