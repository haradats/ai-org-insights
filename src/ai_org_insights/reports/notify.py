"""Optional webhook for watch alerts. Failure is reported and does not hide the alert."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import requests

from ai_org_insights.reports.watch import WatchReport


def post_webhook(
    url: str,
    report: WatchReport,
    *,
    generated_at: str,
    timeout: int = 10,
    sender: Callable[..., Any] | None = None,
) -> str | None:
    """POST when the report contains an alert. Returns an error string, or None."""
    if not report.alerting:
        return None
    payload = {
        "source": "ai-org-insights",
        "generated_at": generated_at,
        "status": "alert",
        "alerts": [item.to_dict() for item in report.items if item.level == "ALERT"],
    }
    body = json.dumps(payload)
    transport = sender or requests.post
    try:
        response = transport(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return str(exc)
    status = getattr(response, "status_code", 200)
    if isinstance(status, int) and status >= 400:
        return f"HTTP {status}"
    return None
