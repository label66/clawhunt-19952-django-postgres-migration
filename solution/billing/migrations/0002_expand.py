# Expand: create the normalized tables alongside legacy_invoices.
# Nothing legacy is touched, so this step is trivially reversible.
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Account",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("email", models.CharField(max_length=255)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={"db_table": "accounts", "ordering": ["id"],
                     "constraints": [models.UniqueConstraint(
                         django.db.models.functions.Lower("email"),
                         name="accounts_email_lower_unique")]},
        ),
        migrations.CreateModel(
            name="QuarantinedInvoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("legacy_id", models.BigIntegerField(unique=True)),
                ("reason", models.CharField(max_length=64)),
                ("raw_payload", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={"db_table": "quarantined_invoices", "ordering": ["legacy_id"]},
        ),
        migrations.CreateModel(
            name="Invoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("legacy_id", models.BigIntegerField(blank=True, null=True, unique=True)),
                ("status", models.CharField(
                    choices=[("draft", "Draft"), ("pending", "Pending"),
                             ("paid", "Paid"), ("overdue", "Overdue"),
                             ("cancelled", "Cancelled"), ("refunded", "Refunded")],
                    max_length=16)),
                ("total_amount", models.DecimalField(decimal_places=2, max_digits=12)),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("account", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="invoices", to="billing.account")),
            ],
            options={"db_table": "invoices", "ordering": ["id"],
                     "constraints": [
                         models.CheckConstraint(
                             condition=models.Q(status__in=[
                                 "draft", "pending", "paid", "overdue",
                                 "cancelled", "refunded"]),
                             name="invoices_status_valid"),
                         models.CheckConstraint(
                             condition=models.Q(total_amount__gte=0),
                             name="invoices_total_non_negative")]},
        ),
        migrations.CreateModel(
            name="InvoiceLineItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                          serialize=False, verbose_name="ID")),
                ("description", models.CharField(max_length=255)),
                ("quantity", models.IntegerField()),
                ("unit_price", models.DecimalField(decimal_places=2, max_digits=12)),
                ("line_total", models.DecimalField(decimal_places=2, max_digits=12)),
                ("position", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("invoice", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="line_items", to="billing.invoice")),
            ],
            options={"db_table": "invoice_line_items",
                     "ordering": ["invoice_id", "position", "id"],
                     "constraints": [
                         models.CheckConstraint(
                             condition=models.Q(quantity__gt=0),
                             name="line_items_quantity_positive"),
                         models.CheckConstraint(
                             condition=models.Q(unit_price__gte=0),
                             name="line_items_unit_price_non_negative"),
                         models.CheckConstraint(
                             condition=models.Q(line_total__gte=0),
                             name="line_items_line_total_non_negative")]},
        ),
    ]
