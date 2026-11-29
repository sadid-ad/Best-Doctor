from django.core.management.base import BaseCommand
from django.utils.text import slugify
from directory.models import Disease, Specialty, Symptom

CORE_DATA = [
    ("Headache", "মাথাব্যথা", "migraine, head pain, tension headache", False, "Neurology", "Medicine"),
    ("Fever", "জ্বর", "high temperature, viral fever, dengue, chills", False, "Medicine", "Pediatrics"),
    ("Cold", "সর্দি", "runny nose, sneezing, nasal congestion, flu", False, "Medicine", "ENT"),
    ("Cough", "কাশি", "dry cough, chest congestion, sore throat, bronchitis", False, "Medicine", "Pulmonology"),
    ("Chest Pain", "বুকব্যথা", "heart pain, angina, tightness in chest", True, "Cardiology", "Medicine"),
    ("Difficulty Breathing", "শ্বাসকষ্ট", "shortness of breath, asthma, wheezing", True, "Pulmonology", "Cardiology"),
    ("Stomach Pain", "পেটব্যথা", "abdominal pain, gastritis, acidity, ulcer", False, "Gastroenterology", "Medicine"),
    ("Back Pain", "কোমর ব্যথা", "lower back pain, spine pain, slip disc", False, "Orthopedics", "Neurology"),
    ("Skin Problems", "চর্মরোগ", "rash, allergy, eczema, acne, itching", False, "Dermatology", "Medicine"),
    ("Eye Problems", "চোখের সমস্যা", "blurred vision, eye pain, red eye, cataract", False, "Ophthalmology", "Medicine"),
    ("Ear Pain", "কান ব্যথা", "ear infection, hearing loss, tinnitus", False, "ENT", "Medicine"),
    ("Tooth Pain", "দাঁত ব্যথা", "toothache, gum bleeding, dental cavity", False, "Dentistry", "Dental"),
    ("Diabetes", "ডায়াবেটিস", "high blood sugar, insulin, endocrine", False, "Endocrinology", "Medicine"),
    ("Heart Problems", "হৃদরোগ", "hypertension, high blood pressure, palpitation", True, "Cardiology", "Medicine"),
    ("Joint Pain", "গিঁটে ব্যথা", "arthritis, knee pain, swelling, rheumatism", False, "Orthopedics", "Rheumatology"),
]


class Command(BaseCommand):
    help = "Seed core everyday symptoms, diseases, and specialty mappings for BEST DOCTORS."

    def handle(self, *args, **options):
        created_count = 0
        for name, name_bn, synonyms, urgent, primary_spec, fallback_spec in CORE_DATA:
            slug = slugify(name)
            symptom, created = Symptom.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "name_bn": name_bn,
                    "synonyms": synonyms,
                    "urgent": urgent,
                },
            )
            if created:
                created_count += 1
            specs = Specialty.objects.filter(name__icontains=primary_spec) | Specialty.objects.filter(
                name__icontains=fallback_spec
            )
            if specs.exists():
                symptom.specialties.add(*specs)
            if name in ("Diabetes", "Heart Problems"):
                disease, _ = Disease.objects.get_or_create(
                    slug=slug + "-condition",
                    defaults={
                        "name": name,
                        "name_bn": name_bn,
                        "synonyms": synonyms,
                        "urgent": urgent,
                    },
                )
                disease.symptoms.add(symptom)
                if specs.exists():
                    disease.specialties.add(*specs)
        self.stdout.write(self.style.SUCCESS(f"Seeded medical search terms (new symptoms: {created_count})."))
