import json
from datetime import datetime, timezone

from ai_org_insights.cli import main

UTC = timezone.utc


def _run(argv, monkeypatch):
    monkeypatch.setenv("AOI_NOW", "2026-12-11T12:00:00+00:00")
    return main(argv)


def test_demo_costs_trend_usage_and_keys(monkeypatch, capsys, tmp_path):
    cache = str(tmp_path / "cache")
    assert _run(["--demo", "--cache-dir", cache, "costs", "--month", "2026-12"], monkeypatch) == 0
    costs = capsys.readouterr().out
    assert "project total 360.00 USD" in costs
    assert "project total 40.00 USD" in costs
    assert "line item total" in costs
    assert "375.00" in costs
    assert "15.00" in costs
    assert "batch api, storage" in costs
    assert "difference = line item total - project total" in costs
    assert "combined" in costs
    assert "400.00" in costs
    assert "Atlas research" in costs

    assert _run(["--demo", "--cache-dir", cache, "trend", "--months", "2"], monkeypatch) == 0
    trend = capsys.readouterr().out
    assert "2026-11" in trend
    assert "570.00" in trend
    assert "400.00" in trend

    assert _run(["--demo", "--cache-dir", cache, "--provider", "xai", "usage"], monkeypatch) == 0
    usage = capsys.readouterr().out
    assert "Chat grok-4" in usage
    assert "by model" in usage

    assert _run(["--demo", "--cache-dir", cache, "keys", "--format", "json"], monkeypatch) == 0
    payload = json.loads(capsys.readouterr().out)
    issues = {item["issue"] for item in payload["findings"]}
    assert {"expired", "unused", "over_broad", "disabled"} <= issues


def test_demo_watch_exits_1_and_balance(monkeypatch, capsys, tmp_path):
    cache = str(tmp_path / "cache")
    code = _run(["--demo", "--cache-dir", cache, "watch", "--no-invites"], monkeypatch)
    assert code == 1
    text = capsys.readouterr().out
    assert "ALERT budget combined" in text
    assert "ALERT spike openai" in text
    assert "ratio=3.00" in text
    assert "demo combined budget 350.00" in text

    assert _run(["--demo", "--cache-dir", cache, "--provider", "xai", "balance"], monkeypatch) == 0
    balance = capsys.readouterr().out
    assert "remaining_usd=42.50" in balance
    assert "raw_cents=-4250" in balance


def test_demo_directory_audit_snapshot_and_invite_guard(monkeypatch, capsys, tmp_path):
    cache = str(tmp_path / "cache")
    assert _run(["--demo", "--cache-dir", cache, "find-user", "grace"], monkeypatch) == 0
    found = capsys.readouterr().out
    assert "grace@example.com" in found
    assert "pending" in found

    assert _run(["--demo", "--cache-dir", cache, "show-project-users", "Atlas"], monkeypatch) == 0
    users = capsys.readouterr().out
    assert "Ada Lovelace" in users
    assert "Grace Hopper" in users

    assert _run(["--demo", "--cache-dir", cache, "audit", "--limit", "5"], monkeypatch) == 0
    audit = capsys.readouterr().out
    assert "api_key.created" in audit
    assert "wildcard" in audit

    assert _run(["--demo", "--cache-dir", cache, "snapshot"], monkeypatch) == 0
    capsys.readouterr()
    assert _run(["--demo", "--cache-dir", cache, "snapshot"], monkeypatch) == 0
    capsys.readouterr()
    assert _run(["--demo", "--cache-dir", cache, "snapshot-diff"], monkeypatch) == 0
    diff = capsys.readouterr().out
    assert "added=0" in diff

    code = _run(
        ["--demo", "--cache-dir", cache, "invite", "new.user@example.com", "--role", "reader"],
        monkeypatch,
    )
    assert code == 2
    assert "dry-run" in capsys.readouterr().err

    assert (
        _run(
            [
                "--demo",
                "--cache-dir",
                cache,
                "invite",
                "new.user@example.com",
                "--project",
                "proj-demo-atlas",
                "--dry-run",
            ],
            monkeypatch,
        )
        == 0
    )
    preview = json.loads(capsys.readouterr().out)
    assert preview["email"] == "new.user@example.com"
    assert preview["projects"] == [{"id": "proj-demo-atlas", "role": "member"}]


def test_doctor_and_detail_export(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("AOI_NOW", "2026-12-11T12:00:00+00:00")
    assert main(["--demo", "doctor"]) == 0
    doctor = capsys.readouterr().out
    assert "mode: demo" in doctor
    assert "2026-12-11" in doctor
    out = tmp_path / "costs.csv"
    assert (
        main(
            [
                "--demo",
                "--cache-dir",
                str(tmp_path / "cache"),
                "costs",
                "--month",
                "2026-11",
                "--detail",
                "--format",
                "csv",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    body = out.read_text(encoding="utf-8")
    assert "gpt-4.1" in body
    assert "Chat grok-4" in body
    saved = capsys.readouterr().out
    assert "saved:" in saved


def test_live_mode_without_keys_is_an_error(capsys):
    assert main(["costs"]) == 2
    assert "no providers configured" in capsys.readouterr().err


def test_clock_is_stable_for_docs():
    assert datetime(2026, 12, 11, 12, tzinfo=UTC).isoformat().startswith("2026-12-11")
