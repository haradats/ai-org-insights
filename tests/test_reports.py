import json
from datetime import datetime, timezone

from ai_org_insights.metadata import EmptyMetadata
from ai_org_insights.providers.demo import DemoOpenAI, DemoXAI, demo_metadata
from ai_org_insights.reports.costs import combine, monthly_trend, summarize_costs
from ai_org_insights.reports.keys import inspect_keys
from ai_org_insights.reports.notify import post_webhook
from ai_org_insights.reports.usage import summarize_usage
from ai_org_insights.reports.watch import WatchItem, WatchReport, evaluate_watch
from ai_org_insights.timeutil import month_bounds

UTC = timezone.utc
NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)


def test_december_demo_costs_and_combined_total():
    openai = DemoOpenAI(NOW)
    xai = DemoXAI(NOW)
    start, end = month_bounds("2026-12")
    openai_rows = openai.list_costs(start, end)
    xai_rows = xai.list_costs(start, end)
    meta = demo_metadata()
    openai_report = summarize_costs(
        openai_rows,
        provider="openai",
        account_id=openai.account_id,
        month="2026-12",
        metadata=meta,
        project_names={},
        user_labels={},
        per_user_supported=False,
    )
    xai_report = summarize_costs(
        xai_rows,
        provider="xai",
        account_id=xai.account_id,
        month="2026-12",
        metadata=meta,
        project_names={},
        user_labels={},
        per_user_supported=False,
    )
    assert openai_report.total_usd == 360
    assert openai_report.line_item_total_usd == 360
    assert openai_report.difference_usd == 0
    openai_checked = summarize_costs(
        openai_rows,
        provider="openai",
        account_id=openai.account_id,
        month="2026-12",
        metadata=meta,
        project_names={},
        user_labels={},
        per_user_supported=False,
        line_item_records=openai.list_line_item_costs(start, end),
    )
    assert openai_checked.total_usd == 360
    assert openai_checked.line_item_total_usd == 375
    assert openai_checked.difference_usd == 15
    storage = next(row for row in openai_checked.by_line_item if row.key == "batch api, storage")
    assert storage.amount_usd == 15
    assert xai_report.total_usd == 40
    assert xai_report.difference_usd == 0
    assert openai_report.by_user is None
    assert xai_report.by_user is None
    atlas = next(row for row in openai_report.by_project if row.key == "proj-demo-atlas")
    assert atlas.amount_usd == 310
    assert atlas.label == "Atlas research"
    assert atlas.owner == "ada@example.com"
    combined = combine([openai_report, xai_report], "2026-12")
    assert combined.total_usd == 400


def test_trend_month_over_month():
    rows = DemoOpenAI(NOW).list_costs(*month_bounds("2026-11"))
    rows += DemoOpenAI(NOW).list_costs(*month_bounds("2026-12"))
    rows += DemoXAI(NOW).list_costs(*month_bounds("2026-11"))
    rows += DemoXAI(NOW).list_costs(*month_bounds("2026-12"))
    points = monthly_trend(rows, ["2026-11", "2026-12"], ["openai", "xai"])
    assert points[0].combined_usd == 570
    assert points[1].combined_usd == 400
    assert points[1].mom_percent == (400 - 570) / 570 * 100


def test_watch_alerts_on_budget_spike_and_stale_invite():
    openai = DemoOpenAI(NOW)
    xai = DemoXAI(NOW)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    records = openai.list_costs(start, NOW) + xai.list_costs(start, NOW)
    report = evaluate_watch(
        records,
        openai.list_invites(),
        now=NOW,
        providers=["openai", "xai"],
        budget_usd=350,
        provider_budgets={"openai": None, "xai": 100},
        spike_ratio=2,
        spike_min_usd=1,
        spike_window_days=7,
        pending_invite_days=7,
        metadata=demo_metadata(),
        invite_support={"openai": True, "xai": False},
    )
    alerts = [item for item in report.items if item.level == "ALERT"]
    codes = {(item.code, item.message.split()[0]) for item in alerts}
    assert ("budget", "combined") in codes
    assert ("project_budget", "openai") in codes
    assert ("spike", "openai") in codes
    assert ("spike", "combined") in codes
    assert ("pending_invite", "openai") in codes
    assert any(item.level == "OK" and item.message.startswith("xai month=") for item in report.items)
    assert any(item.level == "NOTE" and item.message.startswith("xai invites") for item in report.items)
    spike = next(item for item in report.items if item.code == "spike" and item.message.startswith("openai"))
    assert "ratio=3.00" in spike.message


def test_usage_groups_openai_by_user_and_xai_by_model():
    start, end = month_bounds("2026-12")
    openai = summarize_usage(
        DemoOpenAI(NOW).list_usage(start, end),
        provider="openai",
        account_id="org-demo0001",
        month="2026-12",
        user_labels={"user-demo-ada": "ada@example.com", "user-demo-grace": "grace@example.com"},
    )
    assert openai.grouped_by == "user"
    ada = next(row for row in openai.rows if row.key == "user-demo-ada")
    assert ada.label == "ada@example.com"
    assert ada.requests == 6 * 10
    xai = summarize_usage(
        DemoXAI(NOW).list_usage(start, end),
        provider="xai",
        account_id="team-demo0001",
        month="2026-12",
        user_labels={},
    )
    assert xai.grouped_by == "model"
    assert xai.rows[0].key == "Chat grok-4"
    assert xai.rows[0].input_units == 540 * 10


def test_key_findings_cover_both_providers():
    now = NOW
    openai = DemoOpenAI(now)
    xai = DemoXAI(now)
    start = datetime(2026, 9, 1, tzinfo=UTC)
    findings = inspect_keys(
        openai.list_api_keys() + xai.list_api_keys(),
        openai.list_usage(start, now) + xai.list_usage(start, now),
        now=now,
        unused_days=90,
    )
    issues = {(item.provider, item.key_id, item.issue) for item in findings}
    assert ("openai", "key-demo-atlas-stale", "unused") in issues
    assert ("openai", "key-demo-atlas-disabled", "disabled") in issues
    assert ("openai", "key-demo-admin", "over_broad") in issues
    assert ("xai", "key-demo-xai-wild", "over_broad") in issues
    assert ("xai", "key-demo-xai-expired", "expired") in issues
    assert ("xai", "key-demo-xai-idle", "unused") in issues
    assert not any(item.key_id == "key-demo-atlas-active" for item in findings)


def test_webhook_sends_only_alerts():
    alert = WatchReport(items=[WatchItem("ALERT", "budget", "over")])
    quiet = WatchReport(items=[WatchItem("OK", "budget", "under")])
    sent = []

    class Response:
        status_code = 204

    def sender(url, data, headers, timeout):
        sent.append((url, json.loads(data)))
        assert headers["Content-Type"] == "application/json"
        assert timeout == 10
        return Response()

    assert post_webhook("https://hooks.example/aoi", alert, generated_at="t", sender=sender) is None
    assert sent[0][0] == "https://hooks.example/aoi"
    assert sent[0][1]["status"] == "alert"
    assert post_webhook("https://hooks.example/aoi", quiet, generated_at="t", sender=sender) is None
    assert len(sent) == 1


def test_top_n_others_bucket():
    openai = DemoOpenAI(NOW)
    start, end = month_bounds("2026-11")
    report = summarize_costs(
        openai.list_costs(start, end),
        provider="openai",
        account_id="org-demo0001",
        month="2026-11",
        metadata=EmptyMetadata(),
        project_names={},
        user_labels={},
        top_n=1,
    )
    assert [row.key for row in report.by_project] == ["proj-demo-atlas", "(others)"]
    assert report.by_project[1].amount_usd == 150
