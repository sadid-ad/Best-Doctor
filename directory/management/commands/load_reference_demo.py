import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from billing.models import Plan
from directory.models import (
    Chamber,
    District,
    Division,
    Doctor,
    Hospital,
    Schedule,
    Specialty,
    Upazila,
)
from publishing.models import Setting


class Command(BaseCommand):
    help = "Load the owner's screenshots into an empty development directory for visual comparison."

    @transaction.atomic
    def handle(self, **options):
        if not settings.DEBUG:
            raise CommandError("Reference fixtures are for local development.")
        if Doctor.objects.exists() and (
            not Setting.objects.filter(key="preview_notice").exists()
            or Doctor.objects.filter(reference_photo="").exists()
        ):
            raise CommandError(
                "Use an empty development directory before loading the reference fixture."
            )
        inventory = json.loads(
            (settings.BASE_DIR / "static/images/reference.json").read_text(
                encoding="utf-8-sig"
            )
        )
        Setting.objects.update_or_create(
            key="preview_notice",
            defaults={
                "value": "Development preview · Profiles transcribed from supplied screenshots."
            },
        )
        division, _ = Division.objects.get_or_create(
            slug="dhaka", defaults={"name": "Dhaka", "name_bn": "ঢাকা"}
        )
        district, _ = District.objects.get_or_create(
            slug="dhaka",
            defaults={"name": "Dhaka", "name_bn": "ঢাকা", "division": division},
        )
        mirpur, _ = Upazila.objects.get_or_create(
            slug="mirpur",
            defaults={"name": "Mirpur", "name_bn": "মিরপুর", "district": district},
        )
        names = [
            "ল্যাবএইড স্পেশালাইজড হাসপাতাল",
            "স্কিনোলজিক লেজার অ্যান্ড এস্থেটিক সেন্টার",
            "উত্তরা ক্রিসেন্ট হাসপাতাল ও ডায়াগনস্টিক সেন্টার",
            "ধানমন্ডি ক্লিনিক (প্রাঃ) লিঃ",
            "মার্কস মেডিকেল কলেজ হাসপাতাল",
            "সুপার স্পেশালাইজড হাসপাতাল",
        ]
        hospitals = [
            Hospital.objects.get_or_create(
                slug=slugify(name, allow_unicode=True),
                defaults={"name": name, "name_bn": name},
            )[0]
            for name in names
        ]
        for i, row in enumerate(inventory["portraits"]):
            label = row["specialty_bn"]
            specialty, _ = Specialty.objects.get_or_create(
                slug=slugify(label, allow_unicode=True),
                defaults={"name": label, "name_bn": label},
            )
            doctor, _ = Doctor.objects.get_or_create(
                slug=Path(row["path"]).stem,
                defaults={
                    "name": row["name_bn"],
                    "name_bn": row["name_bn"],
                    "specialty": specialty,
                    "reference_photo": "images/" + row["path"],
                    "status": "approved",
                    "verified": False,
                },
            )
            if i == 0:
                doctor.hospital = hospitals[4]
                doctor.location = mirpur
                doctor.experience = 22
                doctor.degrees = "এমবিবিএস, বিসিএস (স্বাস্থ্য), এমএস (ওবিজিওয়াইএন)"
                doctor.min_fee = 1000
                doctor.consultation_types = [
                    "In-Clinic Visit",
                    "Telehealth",
                    "Online Video",
                ]
                doctor.save()
                for name, address, opens, closes, hospital in [
                    (
                        names[4],
                        "মার্কস টাওয়ার, এ/৩, মিরপুর ১৪, ঢাকা-১২০৬",
                        "12:00",
                        "16:00",
                        hospitals[4],
                    ),
                    (
                        "উত্তরা ফার্টিলিটি সেন্টার",
                        "সেক্টর ১৪, উত্তরা",
                        "17:00",
                        "19:00",
                        None,
                    ),
                ]:
                    chamber, _ = Chamber.objects.get_or_create(
                        doctor=doctor,
                        name=name,
                        defaults={
                            "address": address,
                            "hospital": hospital,
                            "fee": 1000,
                        },
                    )
                    for day in (6, 1, 3):
                        Schedule.objects.get_or_create(
                            chamber=chamber, weekday=day, opens=opens, closes=closes
                        )
        for code, limit in [("basic", 1), ("standard", 2), ("pro", None)]:
            Plan.objects.get_or_create(
                code=code,
                defaults={
                    "label": code.title(),
                    "chamber_limit": limit,
                    "monthly_bdt": 0 if code == "basic" else None,
                },
            )
        self.stdout.write(
            "Loaded six reference profiles. No medical verification or billing status granted."
        )
