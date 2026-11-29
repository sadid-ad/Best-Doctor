from django.db import migrations


def seed(apps, schema_editor):
    specialty = apps.get_model("directory", "Specialty")
    specs = {}
    for slug, en, bn in [
        ("general-medicine","General Medicine","মেডিসিন"), ("cardiology","Cardiology","হৃদরোগ"),
        ("dermatology","Dermatology","চর্মরোগ"), ("ophthalmology","Ophthalmology","চক্ষু"),
        ("endocrinology","Endocrinology","হরমোন ও ডায়াবেটিস"),
    ]:
        obj = specialty.objects.filter(name__iexact=en).first() or specialty.objects.filter(name_bn=bn).first()
        if not obj:
            obj, _ = specialty.objects.get_or_create(slug=slug, defaults={"name":en,"name_bn":bn})
        specs[slug] = obj
    for model, slug, en, bn, aliases, urgent, groups in [
        ("Symptom","fever","Fever","জ্বর","temperature, pyrexia",False,["general-medicine"]),
        ("Symptom","headache","Headache","মাথাব্যথা","head pain, মাথা ব্যথা",False,["general-medicine"]),
        ("Symptom","chest-pain","Chest pain","বুকব্যথা","chest discomfort, বুকে ব্যথা, বুক ব্যথা",True,["general-medicine","cardiology"]),
        ("Symptom","skin-problems","Skin problems","ত্বকের সমস্যা","rash, skin rash, চুলকানি",False,["dermatology"]),
        ("Symptom","eye-problems","Eye problems","চোখের সমস্যা","eye irritation, চক্ষু সমস্যা",False,["ophthalmology"]),
        ("Disease","diabetes","Diabetes","ডায়াবেটিস","diabetes mellitus, ডায়াবেটিস, বহুমূত্র",False,["endocrinology","general-medicine"]),
        ("Disease","heart-problems","Heart problems","হৃদরোগ","heart disease, হার্টের সমস্যা",False,["cardiology"]),
    ]:
        term, created = apps.get_model("directory", model).objects.get_or_create(slug=slug, defaults={"name":en,"name_bn":bn,"synonyms":aliases,"urgent":urgent})
        if created:
            term.specialties.add(*(specs[group] for group in groups))


class Migration(migrations.Migration):
    dependencies = [("directory","0007_chamber_active_chamber_area_chamber_instructions_and_more")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
