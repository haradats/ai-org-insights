"""Command-line interface for ai-org-insights."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

from ai_org_insights import __version__
from ai_org_insights.errors import AoiError, ExportError, UnsupportedCapability
from ai_org_insights.models import to_dict
from ai_org_insights.render import dump_json, table
from ai_org_insights.reports.costs import combine, monthly_trend, summarize_costs
from ai_org_insights.reports.directory import build_invite_payload, find_projects, find_users
from ai_org_insights.reports.keys import inspect_keys
from ai_org_insights.reports.notify import post_webhook
from ai_org_insights.reports.present import (
    costs_csv,
    costs_json,
    costs_text,
    detail_csv,
    keys_json,
    keys_text,
    trend_json,
    trend_text,
    usage_json,
    usage_text,
    watch_json,
    watch_text,
)
from ai_org_insights.reports.usage import summarize_usage
from ai_org_insights.reports.watch import WatchItem, evaluate_watch
from ai_org_insights.runtime import (
    build_providers,
    dataset_store,
    resolve_metadata,
    select_providers,
    with_demo_budget,
)
from ai_org_insights.settings import Settings, load_settings, mask_secret
from ai_org_insights.storage.export import write_parquet
from ai_org_insights.storage.snapshots import KINDS, SnapshotStore, diff_records
from ai_org_insights.timeutil import (
    format_iso,
    month_bounds,
    month_label,
    parse_datetime,
    recent_month_labels,
    start_of_month,
)

DETAIL_COLUMNS = [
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aoi",
        description=("Cost, usage, and access reports for OpenAI organizations and xAI teams."),
    )
    parser.add_argument("--version", action="version", version=f"ai-org-insights {__version__}")
    _add_shared(parser, "")
    commands = parser.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser("doctor", help="show resolved configuration")
    _add_shared(doctor, "_cmd")

    costs = commands.add_parser(
        "costs",
        help="monthly costs by project and by line item, with the gap between those totals",
    )
    _add_shared(costs, "_cmd")
    costs.add_argument("--month", help="YYYY-MM (default: current month)")
    costs.add_argument("--top", type=int, default=10)
    costs.add_argument("--detail", action="store_true", help="export one row per daily bucket")
    costs.add_argument("--out")
    costs.add_argument("--bom", action="store_true", help="write a UTF-8 BOM on CSV files")

    trend = commands.add_parser("trend", help="monthly totals and period-over-period change")
    _add_shared(trend, "_cmd")
    trend.add_argument("--months", type=int, default=6)
    trend.add_argument("--out")

    usage = commands.add_parser("usage", help="per-user or per-model activity")
    _add_shared(usage, "_cmd")
    usage.add_argument("--month")
    usage.add_argument("--top", type=int, default=20)
    usage.add_argument("--out")

    audit = commands.add_parser("audit", help="list audit events")
    _add_shared(audit, "_cmd")
    audit.add_argument("--since", help="ISO-8601 start, inclusive")
    audit.add_argument("--until", help="ISO-8601 end, exclusive")
    audit.add_argument("--limit", type=int, default=100)
    audit.add_argument("--actor")
    audit.add_argument("--project")
    audit.add_argument("--out")

    keys = commands.add_parser("keys", help="API key inventory and access findings")
    _add_shared(keys, "_cmd")
    keys.add_argument("--unused-days", type=int)
    keys.add_argument("--out")

    balance = commands.add_parser("balance", help="prepaid balance where the provider exposes one")
    _add_shared(balance, "_cmd")

    members = commands.add_parser("members", help="list organization members")
    _add_shared(members, "_cmd")
    projects = commands.add_parser("projects", help="list projects or the xAI team")
    _add_shared(projects, "_cmd")

    find_user = commands.add_parser("find-user", help="search members and invites")
    _add_shared(find_user, "_cmd")
    find_user.add_argument("query")

    find_project = commands.add_parser("find-project", help="search projects by name or id")
    _add_shared(find_project, "_cmd")
    find_project.add_argument("query")

    show_users = commands.add_parser("show-project-users", help="members of one project")
    _add_shared(show_users, "_cmd")
    show_users.add_argument("project")

    invite = commands.add_parser(
        "invite",
        help="invite a user on OpenAI; demo mode requires --dry-run",
    )
    _add_shared(invite, "_cmd")
    invite.add_argument("email")
    invite.add_argument("--role", default="reader", choices=["owner", "reader"])
    invite.add_argument("--project")
    invite.add_argument("--project-role", default="member", choices=["owner", "member"])
    invite.add_argument("--dry-run", action="store_true")

    watch = commands.add_parser(
        "watch",
        help="budget, spike, and stale-invite check (exit 1 when an alert fires)",
    )
    _add_shared(watch, "_cmd")
    watch.add_argument("--budget", type=float, help="combined month-to-date USD limit")
    watch.add_argument("--openai-budget", type=float)
    watch.add_argument("--xai-budget", type=float)
    watch.add_argument("--spike-ratio", type=float)
    watch.add_argument("--spike-min-usd", type=float)
    watch.add_argument("--spike-window-days", type=int)
    watch.add_argument("--no-invites", action="store_true")
    watch.add_argument("--include-keys", action="store_true", help="also alert on expired API keys")
    watch.add_argument("--webhook-url")

    snapshot = commands.add_parser("snapshot", help="save members, projects, and API keys")
    _add_shared(snapshot, "_cmd")
    snapshot.add_argument("--kind", choices=[*KINDS, "all"], default="all")

    diff = commands.add_parser("snapshot-diff", help="compare the two newest snapshots")
    _add_shared(diff, "_cmd")
    diff.add_argument("--kind", choices=[*KINDS, "all"], default="all")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        settings = _settings_from_args(args)
        handler = {
            "doctor": cmd_doctor,
            "costs": cmd_costs,
            "trend": cmd_trend,
            "usage": cmd_usage,
            "audit": cmd_audit,
            "keys": cmd_keys,
            "balance": cmd_balance,
            "members": cmd_members,
            "projects": cmd_projects,
            "find-user": cmd_find_user,
            "find-project": cmd_find_project,
            "show-project-users": cmd_show_project_users,
            "invite": cmd_invite,
            "watch": cmd_watch,
            "snapshot": cmd_snapshot,
            "snapshot-diff": cmd_snapshot_diff,
        }[args.command]
        return handler(settings, args)
    except (AoiError, ExportError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def cmd_doctor(settings: Settings, args: argparse.Namespace) -> int:
    del args
    now = settings.clock()
    print(f"ai-org-insights {__version__}")
    print(f"mode: {'demo' if settings.demo else 'live'}")
    print(f"clock: {format_iso(now)}")
    print(f"cache: {settings.cache_dir}")
    print(f"config: {settings.config_path or '(none)'}")
    print(f"metadata: {settings.metadata_path or ('demo fixtures' if settings.demo else '(none)')}")
    if settings.demo:
        print("openai: demo fixtures")
        print("xai: demo fixtures")
    else:
        print(
            "openai: "
            + (
                f"org {settings.openai.account_id} key {mask_secret(settings.openai.api_key)}"
                if settings.openai.configured
                else "not configured"
            )
        )
        print(
            "xai: "
            + (
                f"team {settings.xai.account_id} key {mask_secret(settings.xai.api_key)}"
                if settings.xai.configured
                else "not configured"
            )
        )
        if settings.openai.key_from_file or settings.xai.key_from_file:
            print("note: a key was read from the config file; prefer environment variables")
    for provider in build_providers(settings):
        names = ", ".join(sorted(provider.capabilities()))
        print(f"capabilities {provider.name}: {names}")
    print("gaps:")
    print("  openai: no prepaid balance; grouping cost by user_id can return HTTP 400;")
    print("          project totals omit charges with no project; `aoi costs` shows that gap")
    print("  xai: team is the billing unit; no member, project, or invite directory;")
    print("       no per-user cost; API keys have expiry and ACLs but no last-used time")
    return 0


def cmd_costs(settings: Settings, args: argparse.Namespace) -> int:
    _check_top(args.top)
    providers = _selected(settings, args)
    month = args.month or month_label(settings.clock())
    start, end = month_bounds(month)
    store = dataset_store(settings)
    metadata = resolve_metadata(settings)
    reports = []
    records = []
    for provider in providers:
        refresh = _flag(args, "refresh")
        fetched = store.costs(provider, start, end, refresh=refresh)
        line_items = store.line_item_costs(provider, start, end, refresh=refresh)
        records.extend(fetched)
        names = {project.id: project.name for project in _safe_projects(provider)}
        labels = _user_labels(provider)
        reports.append(
            summarize_costs(
                fetched,
                provider=provider.name,
                account_id=provider.account_id,
                month=month,
                metadata=metadata,
                project_names=names,
                user_labels=labels,
                top_n=args.top,
                per_user_supported=False,
                line_item_records=line_items,
            )
        )
    _print_notices(providers)
    report = combine(reports, month)
    fmt = _choice(args, "format", "table")
    if fmt == "parquet" or (fmt == "csv" and args.detail):
        headers, rows = _detail_table(records)
        if fmt == "parquet":
            _require_out(args.out)
            write_parquet(Path(args.out), headers, rows)
            print(f"saved: {args.out}")
            return 0
        _deliver(detail_csv(records), args.out, bom=args.bom)
        return 0
    if fmt == "json":
        text = costs_json(report)
    elif fmt == "csv":
        text = costs_csv(report)
    else:
        text = costs_text(report)
    _deliver(text, args.out, bom=args.bom and fmt == "csv")
    return 0


def cmd_trend(settings: Settings, args: argparse.Namespace) -> int:
    if args.months < 1:
        raise AoiError("--months must be at least 1")
    providers = _selected(settings, args)
    labels = recent_month_labels(settings.clock(), args.months)
    start, _ = month_bounds(labels[0])
    _, end = month_bounds(labels[-1])
    store = dataset_store(settings)
    records = []
    for provider in providers:
        records.extend(store.costs(provider, start, end, refresh=_flag(args, "refresh")))
    _print_notices(providers)
    points = monthly_trend(records, labels, [provider.name for provider in providers])
    fmt = _choice(args, "format", "table")
    text = trend_json(points) if fmt == "json" else trend_text(points, [p.name for p in providers])
    if fmt == "csv":
        raise AoiError("trend supports table and json output")
    if fmt == "parquet":
        raise AoiError("trend does not write parquet; export costs --detail instead")
    _deliver(text, args.out, bom=False)
    return 0


def cmd_usage(settings: Settings, args: argparse.Namespace) -> int:
    _check_top(args.top)
    providers = _selected(settings, args)
    month = args.month or month_label(settings.clock())
    start, end = month_bounds(month)
    store = dataset_store(settings)
    blocks = []
    payload = []
    for provider in providers:
        records = store.usage(provider, start, end, refresh=_flag(args, "refresh"))
        report = summarize_usage(
            records,
            provider=provider.name,
            account_id=provider.account_id,
            month=month,
            user_labels=_user_labels(provider),
            top_n=args.top,
        )
        blocks.append(usage_text(report).rstrip())
        payload.append(usage_json(report))
    _print_notices(providers)
    fmt = _choice(args, "format", "table")
    if fmt == "json":
        text = "[\n" + ",\n".join(item.strip() for item in payload) + "\n]\n"
    elif fmt == "table":
        text = "\n".join(blocks) + "\n"
    else:
        raise AoiError("usage supports table and json output")
    _deliver(text, args.out, bom=False)
    return 0


def cmd_audit(settings: Settings, args: argparse.Namespace) -> int:
    providers = _selected(settings, args)
    since = parse_datetime(args.since) if args.since else None
    until = parse_datetime(args.until) if args.until else None
    events = []
    for provider in providers:
        if not provider.supports("audit"):
            _note(f"{provider.name}: audit logs are not available")
            continue
        events.extend(
            provider.list_audit_events(
                since=since,
                until=until,
                limit=args.limit,
                actor=args.actor,
                project_id=args.project,
            )
        )
    _print_notices(providers)
    events.sort(key=lambda event: event.occurred_at or event.id, reverse=True)
    fmt = _choice(args, "format", "table")
    if fmt == "json":
        text = dump_json([to_dict(event) for event in events]) + "\n"
    elif fmt == "table":
        rows = [
            [
                event.provider,
                format_iso(event.occurred_at) or "",
                event.actor or "",
                event.action or "",
            ]
            for event in events
        ]
        body = table(["provider", "time", "actor", "action"], rows) if rows else "(no events)"
        text = body + "\n"
    else:
        raise AoiError("audit supports table and json output")
    _deliver(text, args.out, bom=False)
    return 0


def cmd_keys(settings: Settings, args: argparse.Namespace) -> int:
    providers = _selected(settings, args)
    unused_days = args.unused_days or settings.unused_key_days
    now = settings.clock()
    store = dataset_store(settings)
    keys = []
    findings = []
    for provider in providers:
        if not provider.supports("api_keys"):
            _note(f"{provider.name}: API key inventory is not available")
            continue
        provider_keys = provider.list_api_keys()
        keys.extend(provider_keys)
        usage = store.usage(
            provider,
            now - timedelta(days=unused_days),
            now,
            refresh=_flag(args, "refresh"),
        )
        findings.extend(
            inspect_keys(
                provider_keys,
                usage,
                now=now,
                unused_days=unused_days,
                expiring_days=settings.expiring_key_days,
            )
        )
    _print_notices(providers)
    fmt = _choice(args, "format", "table")
    text = keys_json(keys, findings) if fmt == "json" else keys_text(keys, findings)
    if fmt not in {"table", "json"}:
        raise AoiError("keys supports table and json output")
    _deliver(text, args.out, bom=False)
    return 0


def cmd_balance(settings: Settings, args: argparse.Namespace) -> int:
    providers = _selected(settings, args)
    shown = False
    for provider in providers:
        if not provider.supports("prepaid_balance"):
            _note(f"{provider.name}: prepaid balance is not available")
            continue
        balance = provider.prepaid_balance()
        shown = True
        remaining = "-" if balance.remaining_usd is None else f"{balance.remaining_usd:.2f}"
        print(
            f"{provider.name} {provider.account_id}  remaining_usd={remaining}  "
            f"raw_cents={balance.raw_total_cents}  "
            f"soft_limit_usd={balance.soft_limit_usd}  "
            f"effective_limit_usd={balance.effective_limit_usd}"
        )
        print(
            "note: prepaid totals in the Management API are USD cents; "
            "published examples use a negative value for remaining credit"
        )
    _print_notices(providers)
    if not shown:
        raise AoiError("none of the selected providers expose a prepaid balance")
    del args
    return 0


def cmd_members(settings: Settings, args: argparse.Namespace) -> int:
    return _print_records(settings, args, "members", lambda provider: provider.list_members())


def cmd_projects(settings: Settings, args: argparse.Namespace) -> int:
    metadata = resolve_metadata(settings)
    providers = _selected(settings, args)
    rows = []
    for provider in providers:
        for project in _safe_projects(provider):
            meta = metadata.lookup(provider.name, project.id)
            rows.append(
                [
                    provider.name,
                    project.id,
                    meta.name if meta and meta.name else project.name,
                    project.status or "",
                    meta.owner if meta and meta.owner else "",
                    "" if not meta or meta.budget_usd is None else f"{meta.budget_usd:.2f}",
                ]
            )
    print(table(["provider", "id", "name", "status", "owner", "budget_usd"], rows))
    return 0


def cmd_find_user(settings: Settings, args: argparse.Namespace) -> int:
    members = []
    invites = []
    for provider in _selected(settings, args):
        members.extend(_safe_members(provider))
        if provider.supports("invites"):
            invites.extend(provider.list_invites())
    found = find_users(members, invites, args.query)
    if not found["members"] and not found["invites"]:
        print(f"no matches for {args.query}")
        return 0
    if found["members"]:
        print("Members")
        print(
            table(
                ["provider", "id", "email", "name", "role"],
                [
                    [member.provider, member.id, member.email or "", member.name or "", member.role or ""]
                    for member in found["members"]
                ],
            )
        )
    if found["invites"]:
        print("Invites")
        print(
            table(
                ["provider", "id", "email", "role", "status"],
                [
                    [invite.provider, invite.id, invite.email, invite.role, invite.status]
                    for invite in found["invites"]
                ],
            )
        )
    return 0


def cmd_find_project(settings: Settings, args: argparse.Namespace) -> int:
    projects = []
    for provider in _selected(settings, args):
        projects.extend(_safe_projects(provider))
    matches = find_projects(projects, args.query)
    if not matches:
        print(f"no matches for {args.query}")
        return 0
    print(
        table(
            ["provider", "id", "name", "status"],
            [[project.provider, project.id, project.name, project.status or ""] for project in matches],
        )
    )
    return 0


def cmd_show_project_users(settings: Settings, args: argparse.Namespace) -> int:
    shown = False
    for provider, project in _matching_projects(_selected(settings, args), args.project):
        shown = True
        if not provider.supports("project_members"):
            _note(f"{provider.name}: project membership is not available for {project.id}")
            continue
        members = provider.list_project_members(project.id)
        print(f"{provider.name} {project.name} ({project.id})")
        if not members:
            print("(no members)")
            continue
        print(
            table(
                ["id", "email", "name", "role"],
                [[member.id, member.email or "", member.name or "", member.role or ""] for member in members],
            )
        )
    if not shown:
        raise AoiError(f"no project matched {args.project}")
    return 0


def cmd_invite(settings: Settings, args: argparse.Namespace) -> int:
    payload = build_invite_payload(args.email, args.role, args.project, args.project_role)
    if args.dry_run:
        print(dump_json(payload))
        return 0
    if settings.demo:
        raise AoiError("refusing to create an invite in demo mode; pass --dry-run to preview it")
    providers = [provider for provider in _selected(settings, args) if provider.supports("invites")]
    if not providers:
        raise AoiError("none of the selected providers can create invites")
    if len(providers) != 1:
        raise AoiError("pass --provider so the invite goes to one organization")
    projects = payload.get("projects")
    invite = providers[0].create_invite(payload["email"], payload["role"], projects)
    print(dump_json(to_dict(invite)))
    return 0


def cmd_watch(settings: Settings, args: argparse.Namespace) -> int:
    settings = _watch_overrides(settings, args)
    settings, demo_note = with_demo_budget(settings)
    providers = _selected(settings, args)
    now = settings.clock()
    month_start = start_of_month(now)
    # Start at midnight so the first day of the spike window is not dropped.
    prior_day = (now - timedelta(days=settings.spike_window_days * 2)).date()
    prior_midnight = datetime.combine(prior_day, datetime.min.time(), tzinfo=now.tzinfo)
    history_start = min(month_start, prior_midnight)
    store = dataset_store(settings)
    records = []
    invites = []
    for provider in providers:
        records.extend(store.costs(provider, history_start, now, refresh=_flag(args, "refresh")))
        if provider.supports("invites") and not args.no_invites:
            invites.extend(provider.list_invites())
    report = evaluate_watch(
        records,
        invites,
        now=now,
        providers=[provider.name for provider in providers],
        budget_usd=settings.budget_usd,
        provider_budgets={
            "openai": settings.openai_budget_usd,
            "xai": settings.xai_budget_usd,
        },
        spike_ratio=settings.spike_ratio,
        spike_min_usd=settings.spike_min_usd,
        spike_window_days=settings.spike_window_days,
        pending_invite_days=settings.pending_invite_days,
        metadata=resolve_metadata(settings),
        check_invites=not args.no_invites,
        invite_support={provider.name: provider.supports("invites") for provider in providers},
    )
    if demo_note:
        report.items.insert(0, WatchItem("NOTE", "config", demo_note))
    if args.include_keys:
        report.items.extend(_expired_key_items(providers, now))
    _print_notices(providers)
    fmt = _choice(args, "format", "table")
    text = watch_json(report) if fmt == "json" else watch_text(report)
    sys.stdout.write(text)
    webhook = args.webhook_url or settings.webhook_url
    if webhook:
        error = post_webhook(webhook, report, generated_at=format_iso(now) or "")
        if error:
            print(f"warn: webhook failed: {error}", file=sys.stderr)
    return 1 if report.alerting else 0


def cmd_snapshot(settings: Settings, args: argparse.Namespace) -> int:
    providers = _selected(settings, args)
    store = SnapshotStore(settings.cache_dir)
    kinds = list(KINDS) if args.kind == "all" else [args.kind]
    now = settings.clock()
    for provider in providers:
        for kind in kinds:
            try:
                records = _snapshot_records(provider, kind)
            except UnsupportedCapability as exc:
                _note(str(exc))
                continue
            path = store.save(provider.name, provider.account_id, kind, records, now)
            print(f"saved: {path}")
    return 0


def cmd_snapshot_diff(settings: Settings, args: argparse.Namespace) -> int:
    providers = _selected(settings, args)
    store = SnapshotStore(settings.cache_dir)
    kinds = list(KINDS) if args.kind == "all" else [args.kind]
    fmt = _choice(args, "format", "table")
    payload = []
    for provider in providers:
        for kind in kinds:
            latest = store.latest(provider.name, provider.account_id, kind)
            previous = store.previous(provider.name, provider.account_id, kind)
            if latest is None:
                print(f"{provider.name} {kind}: no snapshot")
                continue
            if previous is None:
                print(f"{provider.name} {kind}: only one snapshot, nothing to diff")
                continue
            changes = diff_records(previous.get("records") or [], latest.get("records") or [], kind=kind)
            payload.append({"provider": provider.name, "kind": kind, **changes})
            if fmt != "json":
                print(
                    f"{provider.name} {kind}: "
                    f"added={len(changes['added'])} "
                    f"removed={len(changes['removed'])} "
                    f"changed={len(changes['changed'])}"
                )
                for item in changes["added"]:
                    print(f"  added {item.get('id')}")
                for item in changes["removed"]:
                    print(f"  removed {item.get('id')}")
                for item in changes["changed"]:
                    fields = ", ".join(change["field"] for change in item["changes"])
                    print(f"  changed {item['id']}: {fields}")
    if fmt == "json":
        print(dump_json(payload))
    return 0


def _add_shared(parser: argparse.ArgumentParser, suffix: str) -> None:
    parser.add_argument("--demo", action="store_true", dest=f"demo{suffix}")
    parser.add_argument("--config", dest=f"config{suffix}")
    parser.add_argument("--cache-dir", dest=f"cache_dir{suffix}")
    parser.add_argument(
        "--provider",
        choices=["openai", "xai", "all"],
        dest=f"provider{suffix}",
    )
    parser.add_argument(
        "--format",
        choices=["table", "json", "csv", "parquet"],
        dest=f"format{suffix}",
    )
    parser.add_argument("--refresh", action="store_true", dest=f"refresh{suffix}")


def _settings_from_args(args: argparse.Namespace) -> Settings:
    return load_settings(
        config=_pick(args, "config"),
        cache_dir=_pick(args, "cache_dir"),
        demo=bool(_flag(args, "demo")),
    )


def _watch_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    from dataclasses import replace

    updates = {}
    if args.budget is not None:
        updates["budget_usd"] = args.budget
    if args.openai_budget is not None:
        updates["openai_budget_usd"] = args.openai_budget
    if args.xai_budget is not None:
        updates["xai_budget_usd"] = args.xai_budget
    if args.spike_ratio is not None:
        updates["spike_ratio"] = args.spike_ratio
    if args.spike_min_usd is not None:
        updates["spike_min_usd"] = args.spike_min_usd
    if args.spike_window_days is not None:
        updates["spike_window_days"] = args.spike_window_days
    if args.webhook_url:
        updates["webhook_url"] = args.webhook_url
    return replace(settings, **updates) if updates else settings


def _selected(settings: Settings, args: argparse.Namespace):
    which = _choice(args, "provider", "all")
    return select_providers(build_providers(settings), which)


def _pick(args: argparse.Namespace, name: str):
    command_value = getattr(args, f"{name}_cmd", None)
    if command_value not in (None, False, ""):
        return command_value
    value = getattr(args, name, None)
    if value in (None, False, ""):
        return None
    return value


def _flag(args: argparse.Namespace, name: str) -> bool:
    return bool(getattr(args, f"{name}_cmd", False) or getattr(args, name, False))


def _choice(args: argparse.Namespace, name: str, default: str) -> str:
    return _pick(args, name) or default


def _check_top(value: int) -> None:
    if value < 1:
        raise AoiError("--top must be at least 1")


def _require_out(path: str | None) -> None:
    if not path:
        raise AoiError("--format parquet requires --out")


def _deliver(text: str, out: str | None, *, bom: bool) -> None:
    if not out:
        sys.stdout.write(text)
        return
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)
    print(f"saved: {path}")


def _detail_table(records) -> tuple[list[str], list[list[object]]]:
    rows = []
    for record in records:
        raw = to_dict(record)
        rows.append(["" if raw.get(column) is None else raw.get(column) for column in DETAIL_COLUMNS])
    return DETAIL_COLUMNS, rows


def _print_notices(providers) -> None:
    seen: list[str] = []
    for provider in providers:
        for notice in getattr(provider, "notices", []):
            if notice not in seen:
                seen.append(notice)
                _note(notice)


def _note(message: str) -> None:
    print(f"note: {message}", file=sys.stderr)


def _safe_projects(provider):
    try:
        return provider.list_projects()
    except UnsupportedCapability as exc:
        _note(str(exc))
        return []


def _safe_members(provider):
    if not provider.supports("members"):
        _note(f"{provider.name}: member directory is not available")
        return []
    return provider.list_members()


def _user_labels(provider) -> dict[str, str]:
    labels = {}
    if not provider.supports("members"):
        return labels
    try:
        members = provider.list_members()
    except UnsupportedCapability:
        return labels
    for member in members:
        labels[member.id] = member.email or member.name or member.id
    return labels


def _matching_projects(providers, query: str):
    matches = []
    needle = query.lower()
    for provider in providers:
        for project in _safe_projects(provider):
            if query == project.id or needle in project.name.lower():
                matches.append((provider, project))
    return matches


def _snapshot_records(provider, kind: str):
    if kind == "members":
        return provider.list_members()
    if kind == "projects":
        return provider.list_projects()
    if kind == "keys":
        return provider.list_api_keys()
    if kind == "invites":
        return provider.list_invites()
    raise AoiError(f"unknown snapshot kind {kind}")


def _expired_key_items(providers, now):
    items = []
    for provider in providers:
        if not provider.supports("api_keys"):
            continue
        for finding in inspect_keys(provider.list_api_keys(), [], now=now):
            if finding.issue == "expired":
                items.append(
                    WatchItem(
                        "ALERT",
                        "expired_key",
                        f"{finding.provider} {finding.key_id} {finding.detail}",
                    )
                )
    return items


def _print_records(settings, args, kind, fetch) -> int:
    rows = []
    for provider in _selected(settings, args):
        try:
            records = fetch(provider)
        except UnsupportedCapability as exc:
            _note(str(exc))
            continue
        for record in records:
            raw = to_dict(record)
            if kind == "members":
                rows.append(
                    [
                        raw.get("provider", ""),
                        raw.get("id", ""),
                        raw.get("email") or "",
                        raw.get("name") or "",
                        raw.get("role") or "",
                    ]
                )
    headers = ["provider", "id", "email", "name", "role"]
    print(table(headers, rows) if rows else "(none)")
    return 0
