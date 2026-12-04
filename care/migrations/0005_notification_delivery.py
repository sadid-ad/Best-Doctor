from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("care", "0004_appointment_checkout"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField("notification", "event", models.CharField(db_index=True, default="general", max_length=40)),
        migrations.AddField("notification", "message_bn", models.TextField(blank=True)),
        migrations.AddField("notification", "read_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("notification", "event_key", models.CharField(blank=True, max_length=120, null=True)),
        migrations.AddConstraint("notification", models.UniqueConstraint(fields=("user", "event_key"), name="unique_notification_event")),
        migrations.CreateModel(
            name="NotificationDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("channel", models.CharField(max_length=10)),
                ("status", models.CharField(db_index=True, default="queued", max_length=12)),
                ("error", models.CharField(blank=True, max_length=200)),
                ("updated", models.DateTimeField(auto_now=True)),
                ("notification", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="deliveries", to="care.notification")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("notification", "channel"), name="unique_notification_channel")]},
        ),
        migrations.CreateModel(
            name="NotificationPreference",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.BooleanField(default=True)),
                ("whatsapp", models.BooleanField(default=True)),
                ("sms", models.BooleanField(default=True)),
                ("language", models.CharField(choices=[("bn", "বাংলা"), ("en", "English")], default="bn", max_length=2)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="NotificationTemplate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event", models.CharField(max_length=40, unique=True)),
                ("message", models.TextField()),
                ("message_bn", models.TextField()),
            ],
        ),
    ]
