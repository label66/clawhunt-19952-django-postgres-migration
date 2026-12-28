"""Migrated JSON API: byte-for-byte the legacy contract, new schema."""
import json

from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .models import Account, Invoice, InvoiceLineItem
from .normalize import canonical_status, normalize_email, parse_line_items


def present(invoice):
    return {
        "id": invoice.id,
        "customer_email": invoice.account.email,
        "status": invoice.status,
        "line_items": [
            {
                "description": i.description,
                "quantity": i.quantity,
                "unit_price": str(i.unit_price),
                "line_total": str(i.line_total),
            }
            for i in invoice.line_items.all()
        ],
        "total_amount": str(invoice.total_amount),
        "is_deleted": invoice.deleted_at is not None,
        "created_at": invoice.created_at.isoformat(),
    }


def _base_qs(request):
    qs = (Invoice.objects.select_related("account")
          .prefetch_related("line_items").order_by("id"))
    if request.GET.get("include_deleted") not in ("1", "true"):
        qs = qs.filter(deleted_at__isnull=True)
    return qs


@csrf_exempt
def invoice_list(request):
    if request.method == "GET":
        qs = _base_qs(request)
        status = request.GET.get("status")
        if status:
            qs = qs.filter(status=canonical_status(status) or status.strip().lower())
        email = request.GET.get("email")
        if email:
            qs = qs.filter(account__email=email.strip().lower())
        return JsonResponse({"data": [present(i) for i in qs]})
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
        with transaction.atomic():
            account, _ = Account.objects.get_or_create(email=email)
            invoice = Invoice.objects.create(
                account=account, status=status, total_amount=total)
            InvoiceLineItem.objects.bulk_create([
                InvoiceLineItem(invoice=invoice, position=pos, **item)
                for pos, item in enumerate(items)
            ])
        invoice = _base_qs(request).get(id=invoice.id)
        return JsonResponse(present(invoice), status=201)
    return JsonResponse({"error": "method_not_allowed"}, status=405)


def invoice_detail(request, invoice_id):
    if request.method != "GET":
        return JsonResponse({"error": "method_not_allowed"}, status=405)
    invoice = _base_qs(request).filter(id=invoice_id).first()
    if invoice is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse(present(invoice))
