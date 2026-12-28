"""Seed deterministic dirty legacy data (synthetic, example.test only).

Covers the dirt found in production: mixed-case / padded emails,
duplicated customers, orphan invoices (empty email), illegal statuses,
float-error amounts, broken line_items JSON and is_deleted values
outside {0, 1}. Idempotent: refuses to run twice unless --force.
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from billing.models import LegacyInvoice

ROWS = [
    # (email, status, line_items, total, is_deleted)
    ("Alice@Example.Test", "PAID ", [{"description": "Hosting", "quantity": 1, "unit_price": 0.1},
                                     {"description": "Support", "quantity": 1, "unit_price": 0.2}],
     0.1 + 0.2, 0),
    (" alice@example.test ", "paid", [{"description": "Hosting", "quantity": 2, "unit_price": 19.99}],
     39.98, 0),
    ("bob@example.test", "Unpaid", [{"description": "Seats", "quantity": 3, "unit_price": 10.005}],
     30.03, 0),  # 10.005 -> 10.01 HALF_UP, x3 = 30.03
    ("carol@example.test", "awaiting payment", [], 0.0, 0),
    ("dave@example.test", "void", [{"description": "Setup", "quantity": 1, "unit_price": 50.0}],
     50.0, 1),  # soft-deleted, still migratable
    ("erin@example.test", "past-due", [{"description": "Addon", "quantity": 1, "unit_price": 7.5}],
     7.5, 0),
    # --- dirt that must be quarantined, never silently dropped ---
    ("", "paid", [{"description": "Orphan", "quantity": 1, "unit_price": 9.99}], 9.99, 0),
    ("frank@example.test", "unknown_xyz", [{"description": "X", "quantity": 1, "unit_price": 1.0}], 1.0, 0),
    ("grace@example.test", "paid", "{broken json", 12.0, 0),
    ("heidi@example.test", "paid", [{"description": "X", "quantity": 0, "unit_price": 1.0}], 0.0, 0),
    ("ivan@example.test", "paid", [{"description": "X", "quantity": 1, "unit_price": 10.0}], 999.0, 0),
    ("judy@example.test", "paid", [{"description": "X", "quantity": 1, "unit_price": 10.0}], 10.0, 2),
    ("not-an-email", "paid", [{"description": "X", "quantity": 1, "unit_price": 3.0}], 3.0, 0),
    ("kyle@example.test", "paid", [{"description": "X", "quantity": 1, "unit_price": -5.0}], -5.0, 0),
]


class Command(BaseCommand):
    help = "Seed dirty legacy invoices (synthetic example.test data)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true",
                            help="delete existing legacy rows first")

    def handle(self, *args, **options):
        if LegacyInvoice.objects.exists():
            if not options["force"]:
                self.stdout.write("legacy_invoices not empty; use --force to reseed")
                return
            LegacyInvoice.objects.all().delete()
        now = timezone.now()
        LegacyInvoice.objects.bulk_create([
            LegacyInvoice(customer_email=email, status=status, line_items=items,
                          total_amount=total, is_deleted=deleted, created_at=now)
            for email, status, items, total, deleted in ROWS
        ])
        self.stdout.write(f"seeded {len(ROWS)} legacy invoices")
