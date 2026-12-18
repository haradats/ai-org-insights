"""Turn report objects into table, CSV, or JSON payloads."""

from __future__ import annotations

from ai_org_insights.models import to_dict
from ai_org_insights.render import dump_json, fmt_num, fmt_pct, fmt_usd, table
from ai_org_insights.reports.costs import CombinedCostReport, TrendPoint
from ai_org_insights.reports.keys import KeyFinding
from ai_org_insights.reports.usage import UsageReport
from ai_org_insights.reports.watch import WatchReport
from ai_org_insights.storage.export import csv_text


def costs_text(report: CombinedCostReport) -> str:
    blocks = []
    for provider in report.providers:
        blocks.append(
            f"{provider.provider} {provider.account_id}  {provider.month}  "
            f"project total {fmt_usd(provider.total_usd)} USD"
        )
        blocks.append("")
        blocks.append("By project")
        blocks.append(_money_table(["project", "owner", "amount_usd", "share"], provider.by_project))
        blocks.append("")
        blocks.append("By line item")
        blocks.append(_money_table(["line_item", "amount_usd", "share"], provider.by_line_item, owners=False))
        blocks.append("")
        blocks.append(_reconciliation_table(provider.total_usd, provider.line_item_total_usd))
        blocks.append("")
        if provider.by_user is None:
            blocks.append("By user: no per-user amounts in this response. Use `aoi usage` for activity.")
        else:
            blocks.append("By user")
            blocks.append(_money_table(["user", "amount_usd", "share"], provider.by_user, owners=False))
        keyed = [row for row in provider.by_api_key if row.key != "(none)"]
        if keyed:
            blocks.append("")
            blocks.append("By API key")
            blocks.append(_money_table(["api_key", "amount_usd", "share"], keyed, owners=False))
        blocks.append("")
    line_total = sum(item.line_item_total_usd for item in report.providers)
    blocks.append(f"Combined {report.month}")
    rows = [
        [
            item.provider,
            fmt_usd(item.total_usd),
            fmt_usd(item.line_item_total_usd),
            fmt_usd(item.difference_usd),
        ]
        for item in report.providers
    ]
    rows.append(
        [
            "combined",
            fmt_usd(report.total_usd),
            fmt_usd(line_total),
            fmt_usd(line_total - report.total_usd),
        ]
    )
    blocks.append(table(["provider", "project_usd", "line_item_usd", "difference"], rows))
    blocks.append("difference = line item total - project total")
    return "\n".join(blocks).rstrip() + "\n"


def _reconciliation_table(project_total: float, line_item_total: float) -> str:
    rows = [
        ["project total", fmt_usd(project_total)],
        ["line item total", fmt_usd(line_item_total)],
        ["difference", fmt_usd(line_item_total - project_total)],
    ]
    return "Check\n" + table(["", "amount_usd"], rows)


def costs_json(report: CombinedCostReport) -> str:
    return (
        dump_json(
            {
                "month": report.month,
                "total_usd": round(report.total_usd, 6),
                "line_item_total_usd": round(sum(item.line_item_total_usd for item in report.providers), 6),
                "difference_usd": round(
                    sum(item.line_item_total_usd for item in report.providers) - report.total_usd,
                    6,
                ),
                "providers": [
                    {
                        "provider": item.provider,
                        "account_id": item.account_id,
                        "total_usd": round(item.total_usd, 6),
                        "line_item_total_usd": round(item.line_item_total_usd, 6),
                        "difference_usd": round(item.difference_usd, 6),
                        "by_project": [_money_dict(row) for row in item.by_project],
                        "by_line_item": [_money_dict(row) for row in item.by_line_item],
                        "by_user": None
                        if item.by_user is None
                        else [_money_dict(row) for row in item.by_user],
                        "by_api_key": [_money_dict(row) for row in item.by_api_key if row.key != "(none)"],
                    }
                    for item in report.providers
                ],
            }
        )
        + "\n"
    )


def costs_csv(report: CombinedCostReport) -> str:
    headers = ["provider", "section", "key", "label", "owner", "amount_usd", "percent"]
    rows: list[list[object]] = []
    for item in report.providers:
        sections = [
            ("project", item.by_project),
            ("line_item", item.by_line_item),
        ]
        if item.by_user is not None:
            sections.append(("user", item.by_user))
        keyed = [row for row in item.by_api_key if row.key != "(none)"]
        if keyed:
            sections.append(("api_key", keyed))
        for section, money_rows in sections:
            for row in money_rows:
                rows.append(
                    [
                        item.provider,
                        section,
                        row.key,
                        row.label,
                        row.owner,
                        f"{row.amount_usd:.6f}",
                        f"{row.percent:.4f}",
                    ]
                )
        rows.append([item.provider, "total", "project_total", "", "", f"{item.total_usd:.6f}", "100"])
        rows.append(
            [
                item.provider,
                "total",
                "line_item_total",
                "",
                "",
                f"{item.line_item_total_usd:.6f}",
                "100",
            ]
        )
        rows.append([item.provider, "total", "difference", "", "", f"{item.difference_usd:.6f}", ""])
    line_total = sum(item.line_item_total_usd for item in report.providers)
    rows.append(["combined", "total", "project_total", "", "", f"{report.total_usd:.6f}", "100"])
    rows.append(["combined", "total", "line_item_total", "", "", f"{line_total:.6f}", "100"])
    rows.append(["combined", "total", "difference", "", "", f"{line_total - report.total_usd:.6f}", ""])
    return csv_text(headers, rows)


def detail_csv(records) -> str:
    headers = [
        "provider",
        "account_id",
        "bucket_start",
        "project_id",
        "user_id",
        "line_item",
        "api_key_id",
        "amount_usd",
        "currency",
    ]
    rows = []
    for record in records:
        raw = to_dict(record)
        rows.append([raw.get(header) if raw.get(header) is not None else "" for header in headers])
    return csv_text(headers, rows)


def trend_text(points: list[TrendPoint], providers: list[str]) -> str:
    headers = ["month", *providers, "combined", "mom"]
    rows = []
    for point in points:
        row = [point.month]
        row.extend(fmt_usd(point.by_provider.get(name, 0.0)) for name in providers)
        row.append(fmt_usd(point.combined_usd))
        row.append("-" if point.mom_percent is None else fmt_pct(point.mom_percent))
        rows.append(row)
    chart = [(point.month, point.combined_usd) for point in points]
    from ai_org_insights.render import bars

    return table(headers, rows) + "\n\n" + bars(chart) + "\n"


def trend_json(points: list[TrendPoint]) -> str:
    return (
        dump_json(
            [
                {
                    "month": point.month,
                    "by_provider": {key: round(value, 6) for key, value in point.by_provider.items()},
                    "combined_usd": round(point.combined_usd, 6),
                    "mom_percent": None if point.mom_percent is None else round(point.mom_percent, 4),
                }
                for point in points
            ]
        )
        + "\n"
    )


def usage_text(report: UsageReport) -> str:
    header = f"{report.provider} {report.account_id}  {report.month}  by {report.grouped_by}"
    headers = [
        report.grouped_by,
        "input",
        "cached",
        "output",
        "reasoning",
        "requests",
        "projects",
        "active_days",
    ]
    rows = [
        [
            row.label,
            fmt_num(row.input_units),
            fmt_num(row.cached_input_units),
            fmt_num(row.output_units),
            fmt_num(row.reasoning_units),
            fmt_num(row.requests),
            str(row.projects),
            str(row.active_days),
        ]
        for row in report.rows
    ]
    if not rows:
        return header + "\n\n(no usage)\n"
    return header + "\n" + table(headers, rows) + "\n"


def usage_json(report: UsageReport) -> str:
    return (
        dump_json(
            {
                "provider": report.provider,
                "account_id": report.account_id,
                "month": report.month,
                "grouped_by": report.grouped_by,
                "rows": [to_dict(row) for row in report.rows],
            }
        )
        + "\n"
    )


def keys_text(keys, findings: list[KeyFinding]) -> str:
    headers = ["provider", "id", "name", "scope", "project", "expires", "last_used", "acls"]
    rows = []
    for key in keys:
        rows.append(
            [
                key.provider,
                key.id,
                key.name or "",
                key.scope,
                key.project_id or "",
                key.expires_at.date().isoformat() if key.expires_at else "",
                key.last_used_at.date().isoformat() if key.last_used_at else "",
                ",".join(key.acls),
            ]
        )
    blocks = ["API keys", table(headers, rows) if rows else "(none)", "", "Findings"]
    if not findings:
        blocks.append("(none)")
    else:
        finding_rows = [[item.provider, item.key_id, item.issue, item.detail] for item in findings]
        blocks.append(table(["provider", "key", "issue", "detail"], finding_rows))
    return "\n".join(blocks) + "\n"


def keys_json(keys, findings: list[KeyFinding]) -> str:
    return (
        dump_json(
            {
                "keys": [to_dict(key) for key in keys],
                "findings": [to_dict(item) for item in findings],
            }
        )
        + "\n"
    )


def watch_text(report: WatchReport) -> str:
    lines = [f"{item.level} {item.code} {item.message}" for item in report.items]
    return "\n".join(lines) + ("\n" if lines else "")


def watch_json(report: WatchReport) -> str:
    return (
        dump_json(
            {
                "status": "alert" if report.alerting else "ok",
                "items": [item.to_dict() for item in report.items],
            }
        )
        + "\n"
    )


def _money_table(headers, rows, *, owners: bool = True) -> str:
    rendered = []
    for row in rows:
        if owners:
            rendered.append([row.label, row.owner, fmt_usd(row.amount_usd), fmt_pct(row.percent)])
        else:
            rendered.append([row.label, fmt_usd(row.amount_usd), fmt_pct(row.percent)])
    if not rendered:
        return "(no cost in this period)"
    return table(headers, rendered)


def _money_dict(row) -> dict:
    return {
        "key": row.key,
        "label": row.label,
        "owner": row.owner,
        "amount_usd": round(row.amount_usd, 6),
        "percent": round(row.percent, 4),
    }
