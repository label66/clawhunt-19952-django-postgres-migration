"""Legacy schema: one denormalized table, no constraints worth the name.

customer_email is a free-form string (no FK, mixed case / stray spaces,
duplicated customers), status is free text, line_items is a JSON blob,
total_amount is a float, and is_deleted is an integer flag that in the
wild also holds values other than 0/1.
"""
from django.db import models
from django.utils import timezone


class LegacyInvoice(models.Model):
    customer_email = models.CharField(max_length=255, default="")
    status = models.CharField(max_length=64, default="")
    line_items = models.JSONField(default=list)
    total_amount = models.FloatField(default=0.0)
    is_deleted = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "legacy_invoices"
        ordering = ["id"]
