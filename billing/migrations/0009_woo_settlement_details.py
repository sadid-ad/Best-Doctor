from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0008_woodoctororder")]
    operations = [
        migrations.AddField("woodoctororder", "payment_method", models.CharField(blank=True, max_length=80)),
        migrations.AddField("woodoctororder", "paid_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("woodoctororder", "requires_profile_review", models.BooleanField(default=True)),
    ]
