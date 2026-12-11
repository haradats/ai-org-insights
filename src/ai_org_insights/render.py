"""Text, CSV, and JSON rendering."""

from __future__ import annotations

import json
from typing import Any


def fmt_usd(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:,.2f}"


def fmt_num(value: float | None) -> str:
    if value is None:
        return "-"
    if float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}%"


def table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [len(header) for header in headers]
    rendered = [[_clip(cell) for cell in row] for row in rows]
    for row in rendered:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = [
        "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers)),
        "  ".join("-" * width for width in widths),
    ]
    for row in rendered:
        padded = row + [""] * (len(headers) - len(row))
        lines.append("  ".join(padded[index].ljust(widths[index]) for index in range(len(headers))))
    return "\n".join(lines)


def bars(pairs: list[tuple[str, float]]) -> str:
    peak = max((amount for _, amount in pairs), default=0)
    lines = []
    for label, amount in pairs:
        width = 0 if peak <= 0 else int(round(24 * amount / peak))
        lines.append(f"{label}  {fmt_usd(amount):>12}  {'#' * width}")
    return "\n".join(lines)


def dump_json(payload: Any) -> str:
    return json.dumps(payload, indent=2, sort_keys=True)


def _clip(value: str, limit: int = 48) -> str:
    text = "" if value is None else str(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"
