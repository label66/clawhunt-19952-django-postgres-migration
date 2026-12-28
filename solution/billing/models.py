"""Normalized billing schema (Expand/Backfill/Contract result).

accounts 1--n invoices 1--n invoice_line_items; anything that could not
be migrated losslessly lives in quarantined_invoices with its raw payload.
Constraints are enforced at the database level, not only in Python.
"""
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

STATUS_CHOICES = [
    ("draft", "Draft"), ("pending", "Pending"), ("paid", "Paid"),
    ("overdue", "Overdue"), ("cancelled", "Cancelled"),
    ("refunded", "Refunded"),
]


class Account(models.Model):
    email = models.CharField(max_length=255)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "accounts"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_email_lower_unique"),
        ]


class Invoice(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE,
                                related_name="invoices")
    legacy_id = models.BigIntegerField(unique=True, null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "invoices"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=[c[0] for c in STATUS_CHOICES]),
                name="invoices_status_valid"),
            models.CheckConstraint(
                condition=models.Q(total_amount__gte=0),
                name="invoices_total_non_negative"),
        ]


class InvoiceLineItem(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE,
                                related_name="line_items")
    description = models.CharField(max_length=255)
    quantity = models.IntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    position = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "invoice_line_items"
        ordering = ["invoice_id", "position", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0),
                                   name="line_items_quantity_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0),
                                   name="line_items_unit_price_non_negative"),
            models.CheckConstraint(condition=models.Q(line_total__gte=0),
                                   name="line_items_line_total_non_negative"),
        ]


class QuarantinedInvoice(models.Model):
    legacy_id = models.BigIntegerField(unique=True)
    reason = models.CharField(max_length=64)
    raw_payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "quarantined_invoices"
        ordering = ["legacy_id"]
