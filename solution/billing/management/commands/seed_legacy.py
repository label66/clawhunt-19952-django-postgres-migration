from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Legacy seeding is disabled after the contract migration."

    def handle(self, *args, **options):
        raise CommandError(
            "legacy_invoices was dropped by the contract migration; "
            "create invoices via POST /api/invoices/ instead.")
