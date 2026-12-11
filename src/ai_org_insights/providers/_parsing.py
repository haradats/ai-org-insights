"""Shared response parsing helpers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


def float_or_zero(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    if value is None:
        return False
    return bool(value)


def find_email(value: Any) -> str | None:
    if isinstance(value, dict):
        email = value.get("email")
        if isinstance(email, str) and "@" in email:
            return email
        for nested in value.values():
            found = find_email(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_email(nested)
            if found:
                return found
    return None


def credit_cents_to_usd(raw: str) -> float:
    """Convert an xAI prepaid ``val`` (USD cents as a string) to remaining USD.

    Published examples show a successful purchase and the balance total as
    negative cents (``"-1000"`` is a $10 credit). Postpaid invoice previews
    use the same sign for ``prepaidCredits``. A negative value is treated as
    credit remaining on the team.
    """
    try:
        cents = Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid cents value {raw!r}") from exc
    return float((-cents) / Decimal(100))


def positive_cents_to_usd(raw: str) -> float:
    """Spending limits are positive USD cents (``"20000"`` is $200)."""
    try:
        cents = Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid cents value {raw!r}") from exc
    return float(cents / Decimal(100))


def pick(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def classify_unit(unit_type: str | None) -> str:
    text = (unit_type or "").lower()
    if "cached" in text:
        return "cached"
    if "reason" in text:
        return "reasoning"
    if "completion" in text or "output" in text:
        return "output"
    if "prompt" in text or "input" in text:
        return "input"
    return "other"
