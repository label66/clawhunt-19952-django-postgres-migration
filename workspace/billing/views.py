"""Legacy JSON API. The response contract (instruction.md) must survive
the schema migration unchanged: normalized email/status presentation,
money as 2-decimal strings, soft-deleted rows hidden unless requested.
"""
import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .models import LegacyInvoice
from .normalize import canonical_status, money, normalize_email, parse_line_items


def present(row):
    items, _ = parse_line_items(row.line_items)
    total = money(row.total_amount)
    return {
        "id": row.id,
        "customer_email": normalize_email(row.customer_email)
        or (row.customer_email or "").strip().lower(),
        "status": canonical_status(row.status) or (row.status or "").strip().lower(),
        "line_items": [
            {
                "description": i["description"],
                "quantity": i["quantity"],
                "unit_price": str(i["unit_price"]),
                "line_total": str(i["line_total"]),
            }
            for i in (items or [])
        ],
        "total_amount": str(total) if total is not None else "0.00",
        "is_deleted": bool(row.is_deleted),
        "created_at": row.created_at.isoformat(),
    }


def _include_deleted(request):
    return request.GET.get("include_deleted") in ("1", "true")


@csrf_exempt
def invoice_list(request):
    if request.method == "GET":
        qs = LegacyInvoice.objects.all().order_by("id")
        if not _include_deleted(request):
            qs = qs.filter(is_deleted=0)
        status = request.GET.get("status")
        rows = [present(r) for r in qs]
        if status:
            wanted = canonical_status(status) or status.strip().lower()
            rows = [r for r in rows if r["status"] == wanted]
        email = request.GET.get("email")
        if email:
            wanted = email.strip().lower()
            rows = [r for r in rows if r["customer_email"] == wanted]
        return JsonResponse({"data": rows})
    if request.method == "POST":
        try:
            payload = json.loads(request.body or b"{}")
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"error": "invalid_json"}, status=400)
        email = normalize_email(payload.get("customer_email"))
        status = canonical_status(payload.get("status"))
        items, total = parse_line_items(payload.get("line_items"))
        if email is None:
            return JsonResponse({"error": "invalid_email"}, status=400)
        if status is None:
            return JsonResponse({"error": "invalid_status"}, status=400)
        if items is None:
            return JsonResponse({"error": "invalid_line_items"}, status=400)
        row = LegacyInvoice.objects.create(
            customer_email=email,
            status=status,
            line_items=[
                {"description": i["description"], "quantity": i["quantity"],
                 "unit_price": float(i["unit_price"])}
                for i in items
            ],
            total_amount=float(total),
            is_deleted=0,
        )
        return JsonResponse(present(row), status=201)
    return JsonResponse({"error": "method_not_allowed"}, status=405)


def invoice_detail(request, invoice_id):
    if request.method != "GET":
        return JsonResponse({"error": "method_not_allowed"}, status=405)
    qs = LegacyInvoice.objects.filter(id=invoice_id)
    if not _include_deleted(request):
        qs = qs.filter(is_deleted=0)
    row = qs.first()
    if row is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse(present(row))
