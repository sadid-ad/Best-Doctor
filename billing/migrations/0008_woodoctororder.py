from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("billing", "0007_doctor_checkout")]
    operations = [
        migrations.AlterField(
            model_name="payment", name="status",
            field=models.CharField(
                choices=[("pending", "pending"), ("settled", "settled"), ("failed", "failed"), ("refunded", "refunded")],
                default="pending", max_length=20,
            ),
        ),
        migrations.CreateModel(
            name="WooDoctorOrder",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order_id", models.PositiveBigIntegerField(blank=True, null=True, unique=True)),
                ("payment_url", models.URLField(blank=True, max_length=2048)),
                ("status", models.CharField(default="pending", max_length=12)),
                ("transaction_id", models.CharField(blank=True, max_length=120, null=True, unique=True)),
                ("amount", models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ("currency", models.CharField(default="USD", max_length=3)),
                ("request", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="woo_order", to="billing.planrequest")),
            ],
        ),
    ]
