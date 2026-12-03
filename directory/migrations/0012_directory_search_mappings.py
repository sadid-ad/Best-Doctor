from django.db import migrations


def seed_mappings(apps, schema_editor):
    alias = schema_editor.connection.alias
    departments = apps.get_model("directory", "Department").objects.using(alias)
    specialties = apps.get_model("directory", "Specialty").objects.using(alias)
    groups = {}
    for slug, name, bangla, department_slug, department_name, department_bangla, alternatives in (
        ("neurology", "Neurology", "নিউরোলজি", "neurosciences", "Neurosciences", "স্নায়ুরোগ বিভাগ", ("Neurologist",)),
        ("general-medicine", "General Medicine", "মেডিসিন", "internal-medicine", "Internal Medicine", "মেডিসিন বিভাগ", ("Medicine", "General Physician", "Internal Medicine")),
        ("pulmonology", "Pulmonology", "বক্ষব্যাধি", "internal-medicine", "Internal Medicine", "মেডিসিন বিভাগ", ("Respiratory Medicine", "Chest Medicine")),
        ("cardiology", "Cardiology", "কার্ডিওলজি", "cardiology-thoracic", "Cardiology & Thoracic", "হৃদরোগ বিভাগ", ("Cardiologist",)),
        ("dermatology", "Dermatology", "চর্মরোগ", "dermatology", "Dermatology", "চর্মরোগ বিভাগ", ("Dermatologist",)),
    ):
        department, _ = departments.get_or_create(
            slug=department_slug, defaults={"name": department_name, "name_bn": department_bangla}
        )
        specialty, _ = specialties.get_or_create(
            slug=slug, defaults={"name": name, "name_bn": bangla, "department": department}
        )
        matched = specialties.filter(name__in=(specialty.name, *alternatives))
        matched.filter(department__isnull=True).update(department=department)
        groups[slug] = list(matched)

    for model, slug, name, bangla, aliases, group_slugs in (
        ("Symptom", "headache", "Headache", "মাথাব্যথা", ("head pain", "migraine", "মাথা ব্যথা"), ("neurology",)),
        ("Symptom", "fever", "Fever", "জ্বর", ("high temperature", "pyrexia", "জর"), ("general-medicine",)),
        ("Symptom", "cough", "Cough", "কাশি", ("dry cough", "coughing", "শুকনো কাশি"), ("general-medicine", "pulmonology")),
        ("Disease", "heart-problems", "Heart problems", "হৃদরোগ", ("heart problem", "heart disease", "হার্টের সমস্যা"), ("cardiology",)),
        ("Symptom", "skin-problems", "Skin problems", "ত্বকের সমস্যা", ("skin problem", "rash", "চর্মরোগ", "ত্বকের সমস্যা"), ("dermatology",)),
    ):
        terms = apps.get_model("directory", model).objects.using(alias)
        term, _ = terms.get_or_create(slug=slug, defaults={"name": name, "name_bn": bangla})
        existing = [value.strip() for value in term.synonyms.split(",") if value.strip()]
        terms.filter(pk=term.pk).update(synonyms=", ".join(dict.fromkeys([*existing, *aliases])))
        term.specialties.add(*(specialty for group in group_slugs for specialty in groups[group]))


class Migration(migrations.Migration):
    dependencies = [("directory", "0011_doctorprofilecompletion")]
    operations = [migrations.RunPython(seed_mappings, migrations.RunPython.noop)]
