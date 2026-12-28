"""Shared normalization rules (the contract in instruction.md).

Used by the legacy API presentation layer and the migrated API.
The backfill migration carries its own frozen copy, as migrations must.
"""
import math
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

CANONICAL_STATUSES = ("draft", "pending", "paid", "overdue", "cancelled", "refunded")

STATUS_ALIASES = {
    "draft": "draft", "new": "draft",
    "pending": "pending", "unpaid": "pending", "open": "pending",
    "awaiting_payment": "pending", "awaitingpayment": "pending",
    "paid": "paid", "completed": "paid", "settled": "paid",
    "overdue": "overdue", "late": "overdue", "past_due": "overdue",
    "cancelled": "cancelled", "canceled": "cancelled", "void": "cancelled",
    "refunded": "refunded", "refund": "refunded",
}


def canonical_status(raw):
    if not isinstance(raw, str):
        return None
    key = re.sub(r"[\s\-]+", "_", raw.strip().lower())
    return STATUS_ALIASES.get(key)


def normalize_email(raw):
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    return email if EMAIL_RE.match(email) else None


def money(value):
    """Decimal(str(value)) quantized ROUND_HALF_UP to cents, or None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if not amount.is_finite():
        return None
    try:
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def parse_line_items(raw):
    """Return (items, total) or (None, None) when structurally invalid.

    Each item: {description: str, quantity: int > 0,
    unit_price: Decimal cents >= 0, line_total: Decimal cents}.
    """
    if not isinstance(raw, list):
        return None, None
    items, total = [], Decimal("0.00")
    for entry in raw:
        if not isinstance(entry, dict):
            return None, None
        description = entry.get("description")
        quantity = entry.get("quantity")
        if not isinstance(description, str) or not description.strip():
            return None, None
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            return None, None
        unit_price = money(entry.get("unit_price"))
        if unit_price is None or unit_price < 0:
            return None, None
        line_total = (unit_price * quantity).quantize(CENT, rounding=ROUND_HALF_UP)
        items.append({
            "description": description.strip(),
            "quantity": quantity,
            "unit_price": unit_price,
            "line_total": line_total,
        })
        total += line_total
    return items, total.quantize(CENT)


def classify_legacy(row):
    """Classify one legacy row dict.

    Returns (reason, parsed): reason is None for a migratable invoice,
    otherwise the exact quarantine reason code from instruction.md.
    Priority order is part of the contract.
    """
    email = normalize_email(row.get("customer_email"))
    if email is None:
        return "invalid_email", None
    status = canonical_status(row.get("status"))
    if status is None:
        return "invalid_status", None
    is_deleted = row.get("is_deleted")
    if isinstance(is_deleted, bool) or is_deleted not in (0, 1):
        return "invalid_is_deleted", None
    items, items_total = parse_line_items(row.get("line_items"))
    if items is None:
        return "invalid_line_items", None
    total = money(row.get("total_amount"))
    if total is None or total < 0:
        return "invalid_total", None
    if total != items_total:
        return "total_mismatch", None
    return None, {
        "email": email, "status": status, "is_deleted": is_deleted,
        "items": items, "total": total,
    }
