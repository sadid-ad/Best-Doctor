from django.db import migrations


def default_plans(apps, schema_editor):
    plan = apps.get_model("billing", "Plan")
    for code, limit in [("basic", 1), ("standard", 2), ("pro", None)]:
        plan.objects.get_or_create(code=code, defaults={"label": code.title(), "chamber_limit": limit,
                                                       "monthly_bdt": 0 if code == "basic" else None})


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(default_plans, migrations.RunPython.noop)]

