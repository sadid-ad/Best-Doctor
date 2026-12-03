from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("directory", "0012_directory_search_mappings")]
    operations = [
        migrations.AddField("chamber", "clinic_name", models.CharField(max_length=200, blank=True)),
    ]
