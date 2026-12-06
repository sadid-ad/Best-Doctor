from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0009_woo_settlement_details")]

    operations = [
        migrations.AddField(
            model_name="plan",
            name=name,
            field=models.TextField(
                label, blank=True,
                help_text="One benefit per line. Leave blank to use the defaults. The chamber limit is shown separately.",
            ),
        )
        for name, label in (("benefits_en", "Benefits (English)"), ("benefits_bn", "Benefits (Bangla)"))
    ]
