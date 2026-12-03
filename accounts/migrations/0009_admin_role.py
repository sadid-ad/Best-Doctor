from django.db import migrations
import accounts.models


def normalize_admin_role(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.using(schema_editor.connection.alias).filter(is_superuser=True).update(
        role="admin", is_staff=True
    )


class Migration(migrations.Migration):
    dependencies = [("accounts", "0008_user_onboarding_plan")]
    operations = [
        migrations.AlterModelManagers("user", [("objects", accounts.models.AccountManager())]),
        migrations.RunPython(normalize_admin_role, migrations.RunPython.noop),
    ]
