from decimal import Decimal

from django.db import migrations, models


def configure_listing_prices(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    plans = Plan.objects.using(schema_editor.connection.alias)
    for code, price, limit in (("basic", "0", 1), ("standard", "1000", 2), ("pro", "1500", None)):
        plans.get_or_create(code=code, defaults={"label": code.title(), "chamber_limit": limit})
        plans.filter(code=code, monthly_usd__isnull=True).update(monthly_usd=Decimal(price))


class Migration(migrations.Migration):
    dependencies = [("billing", "0006_paymenttransaction_and_more")]
    operations = [
        migrations.AddField("plan", "monthly_usd", models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)),
        migrations.AddField("payment", "currency", models.CharField(max_length=3, default="BDT")),
        migrations.AddField("planrequest", "quoted_usd", models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
        migrations.AddField("planrequest", "checkout_reference", models.CharField(max_length=120, blank=True)),
        migrations.RunPython(configure_listing_prices, migrations.RunPython.noop),
    ]
