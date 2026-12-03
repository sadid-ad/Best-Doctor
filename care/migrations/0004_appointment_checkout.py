from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("care", "0003_consultationsession_consultationmessage")]
    operations = [
        migrations.AddField("appointment", "email", models.EmailField(max_length=254, blank=True)),
        migrations.CreateModel(
            name="AppointmentPayment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.DecimalField(max_digits=12, decimal_places=2)),
                ("currency", models.CharField(max_length=3, default="BDT")),
                ("hold_until", models.DateTimeField(db_index=True)),
                ("order_id", models.PositiveBigIntegerField(blank=True, null=True, unique=True)),
                ("payment_url", models.URLField(blank=True, max_length=2048)),
                ("transaction_id", models.CharField(blank=True, max_length=120, null=True, unique=True)),
                ("method", models.CharField(blank=True, max_length=80)),
                ("status", models.CharField(default="pending", max_length=20)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                ("received_amount", models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ("received_currency", models.CharField(blank=True, max_length=3)),
                ("appointment", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="payment", to="care.appointment")),
            ],
        ),
    ]
