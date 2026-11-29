import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import TestCase

from directory.models import Chamber, Doctor, Schedule
from directory.wordpress_profiles import extract_profile


class PublicImportTests(TestCase):
    def test_capture_and_repeatable_import(self):
        profile = extract_profile("""
            <div class="profile-main"><p class="profile-cred">Source qualification</p></div>
            <div class="quick-facts"><div><p>Consultation Type</p><b>Telehealth</b></div></div>
            <div class="chamber-card"><p class="chamber-name">Local clinic</p>
            <p class="chamber-addr">Local address</p><div class="chamber-meta">
            <span>Mon, Fri: 10:00 PM – 2:00 AM</span><span>Fee: 500</span></div></div>
        """)
        source = {
            "pages": [],
            "posts": [],
            "doctor_hospital": [],
            "doctor_tag": [],
            "doctor_designation": [],
            "media": {},
            "doctor_city": [],
            "doctor_specialty": [
                {"id": 3, "slug": "medicine", "name": "Medicine", "description": ""}
            ],
            "doctor": [
                {
                    "id": 1,
                    "slug": "নমুনা",
                    "title": {"rendered": "নমুনা"},
                    "content": {"rendered": ""},
                    "featured_media": 0,
                    "doctor_hospital": [],
                    "doctor_designation": [],
                    "doctor_specialty": [3],
                    "doctor_tag": [],
                    "doctor_city": [],
                }
            ],
        }
        with TemporaryDirectory() as root:
            Path(root, "public.json").write_text(json.dumps(source), encoding="utf-8")
            Path(root, "profiles.json").write_text(
                json.dumps({"1": profile}), encoding="utf-8"
            )
            call_command(
                "import_public_snapshot", root, dry_run=True, stdout=StringIO()
            )
            self.assertFalse(Doctor.objects.exists())
            for _ in range(2):
                call_command("import_public_snapshot", root, stdout=StringIO())
            doc = Doctor.objects.get()
            self.assertEqual(
                (doc.slug, doc.degrees, doc.status),
                ("নমুনা", "Source qualification", "pending"),
            )
            self.assertFalse(Doctor.public().exists())
            self.assertEqual(Chamber.objects.get().fee, 500)
            self.assertEqual(Schedule.objects.count(), 2)
