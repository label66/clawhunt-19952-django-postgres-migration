# Legacy schema, as inherited. Do not edit: candidates build on top of it.
from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="LegacyInvoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("customer_email", models.CharField(default="", max_length=255)),
                ("status", models.CharField(default="", max_length=64)),
                ("line_items", models.JSONField(default=list)),
                ("total_amount", models.FloatField(default=0.0)),
                ("is_deleted", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={"db_table": "legacy_invoices", "ordering": ["id"]},
        ),
    ]
