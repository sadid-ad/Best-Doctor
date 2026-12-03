from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import directory.storage


class Migration(migrations.Migration):
    dependencies = [
        ("directory", "0010_department_alter_hospital_kind_doctor_department_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="DoctorProfileCompletion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("details", models.JSONField(blank=True, default=dict)),
                ("bmdc_number", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                ("portrait", models.FileField(blank=True, storage=directory.storage.PrivateStorage(), upload_to="profile-drafts/")),
                ("certificate", models.FileField(blank=True, storage=directory.storage.PrivateStorage(), upload_to="profile-drafts/")),
                ("registration_certificate", models.FileField(blank=True, storage=directory.storage.PrivateStorage(), upload_to="profile-drafts/")),
                ("supporting_documents", models.FileField(blank=True, storage=directory.storage.PrivateStorage(), upload_to="profile-drafts/")),
                ("doctor", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="profile_completion", to="directory.doctor")),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
