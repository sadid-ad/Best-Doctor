from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_user_email_verified_user_phone_verified_phoneotp"),
        ("billing", "0007_doctor_checkout"),
    ]
    operations = [
        migrations.AddField(
            model_name="user",
            name="onboarding_plan",
            field=models.ForeignKey(
                to="billing.plan", null=True, blank=True, related_name="+",
                on_delete=django.db.models.deletion.SET_NULL,
            ),
        ),
    ]
