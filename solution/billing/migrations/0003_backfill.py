# Backfill: copy legacy_invoices into the normalized tables.
# Idempotent (keyed by legacy_id / normalized email), reversible
# (reverse clears the new tables; legacy is untouched until contract).
# Normalization logic is frozen here on purpose: migrations must not
# import live application code.
import math
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import migrations

CENT = Decimal("0.01")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALIASES = {
    "draft": "draft", "new": "draft",
    "pending": "pending", "unpaid": "pending", "open": "pending",
    "awaiting_payment": "pending", "awaitingpayment": "pending",
    "paid": "paid", "completed": "paid", "settled": "paid",
    "overdue": "overdue", "late": "overdue", "past_due": "overdue",
    "cancelled": "cancelled", "canceled": "cancelled", "void": "cancelled",
    "refunded": "refunded", "refund": "refunded",
}


def _status(raw):
    if not isinstance(raw, str):
        return None
    return ALIASES.get(re.sub(r"[\s\-]+", "_", raw.strip().lower()))


def _email(raw):
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    return email if EMAIL_RE.match(email) else None


def _money(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value).strip())
        if not amount.is_finite():
            return None
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, AttributeError):
        return None


def _items(raw):
    if not isinstance(raw, list):
        return None, None
    items, total = [], Decimal("0.00")
    for entry in raw:
        if not isinstance(entry, dict):
            return None, None
        desc, qty = entry.get("description"), entry.get("quantity")
        if not isinstance(desc, str) or not desc.strip():
            return None, None
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            return None, None
        unit = _money(entry.get("unit_price"))
        if unit is None or unit < 0:
            return None, None
        line_total = (unit * qty).quantize(CENT, rounding=ROUND_HALF_UP)
        items.append({"description": desc.strip(), "quantity": qty,
                      "unit_price": unit, "line_total": line_total})
        total += line_total
    return items, total.quantize(CENT)


def _classify(row):
    """(reason, parsed); reason None means migratable. Order is contractual."""
    email = _email(row.customer_email)
    if email is None:
        return "invalid_email", None
    status = _status(row.status)
    if status is None:
        return "invalid_status", None
    if isinstance(row.is_deleted, bool) or row.is_deleted not in (0, 1):
        return "invalid_is_deleted", None
    items, items_total = _items(row.line_items)
    if items is None:
        return "invalid_line_items", None
    total = _money(row.total_amount)
    if total is None or total < 0:
        return "invalid_total", None
    if total != items_total:
        return "total_mismatch", None
    return None, {"email": email, "status": status, "items": items, "total": total}


def _raw_payload(row):
    total = row.total_amount
    return {
        "id": row.id,
        "customer_email": row.customer_email,
        "status": row.status,
        "line_items": row.line_items,
        # str() keeps NaN/Infinity representable in JSON.
        "total_amount": str(total),
        "is_deleted": row.is_deleted,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _reset_sequences(schema_editor, max_legacy_id):
    """Advance sequences past every id we inserted explicitly.

    Invoices additionally jump past the largest legacy id (including
    quarantined rows), so API-created invoices can never collide with
    any historical legacy id.
    """
    vendor = schema_editor.connection.vendor
    with schema_editor.connection.cursor() as cursor:
        if vendor == "postgresql":
            for table in ("accounts", "invoice_line_items",
                          "quarantined_invoices"):
                cursor.execute(
                    "SELECT setval(pg_get_serial_sequence(%s, 'id'),"
                    " COALESCE((SELECT MAX(id) FROM " + table + "), 1),"
                    " (SELECT MAX(id) FROM " + table + ") IS NOT NULL)",
                    [table])
            if max_legacy_id is not None:
                cursor.execute(
                    "SELECT setval(pg_get_serial_sequence('invoices', 'id'),"
                    " %s, true)", [max_legacy_id])
        elif vendor == "sqlite" and max_legacy_id is not None:
            cursor.execute(
                "UPDATE sqlite_sequence SET seq = MAX(seq, %s)"
                " WHERE name = 'invoices'", [max_legacy_id])
            if cursor.rowcount == 0:
                cursor.execute(
                    "INSERT INTO sqlite_sequence (name, seq)"
                    " VALUES ('invoices', %s)", [max_legacy_id])


def forwards(apps, schema_editor):
    LegacyInvoice = apps.get_model("billing", "LegacyInvoice")
    Account = apps.get_model("billing", "Account")
    Invoice = apps.get_model("billing", "Invoice")
    InvoiceLineItem = apps.get_model("billing", "InvoiceLineItem")
    QuarantinedInvoice = apps.get_model("billing", "QuarantinedInvoice")

    max_legacy_id = None
    for row in LegacyInvoice.objects.all().order_by("id").iterator():
        max_legacy_id = row.id
        reason, parsed = _classify(row)
        if reason is not None:
            Invoice.objects.filter(legacy_id=row.id).delete()
            QuarantinedInvoice.objects.update_or_create(
                legacy_id=row.id,
                defaults={"reason": reason, "raw_payload": _raw_payload(row)})
            continue
        QuarantinedInvoice.objects.filter(legacy_id=row.id).delete()
        account, _ = Account.objects.get_or_create(email=parsed["email"])
        # Preserve the legacy id so API ids stay stable. Match on id or
        # legacy_id so re-running after a rollback cycle (where rows
        # created via the API were restored into legacy) stays idempotent.
        invoice = (Invoice.objects.filter(legacy_id=row.id).first()
                   or Invoice.objects.filter(id=row.id).first()
                   or Invoice(id=row.id))
        invoice.legacy_id = row.id
        invoice.account = account
        invoice.status = parsed["status"]
        invoice.total_amount = parsed["total"]
        invoice.deleted_at = row.created_at if row.is_deleted == 1 else None
        invoice.created_at = row.created_at
        invoice.updated_at = row.created_at
        invoice.save()
        invoice.line_items.all().delete()
        InvoiceLineItem.objects.bulk_create([
            InvoiceLineItem(invoice=invoice, position=pos, **item)
            for pos, item in enumerate(parsed["items"])
        ])
    _reset_sequences(schema_editor, max_legacy_id)


def backwards(apps, schema_editor):
    # Legacy table still holds everything at this stage; just clear the
    # normalized copy so a re-run of forwards starts clean.
    apps.get_model("billing", "InvoiceLineItem").objects.all().delete()
    apps.get_model("billing", "Invoice").objects.all().delete()
    apps.get_model("billing", "QuarantinedInvoice").objects.all().delete()
    apps.get_model("billing", "Account").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_expand")]
    operations = [migrations.RunPython(forwards, backwards)]
