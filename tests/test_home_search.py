from django.test import TestCase
from django.urls import reverse

from directory.models import District, Division, Doctor, Hospital, Specialty


class PatientHomeSearchTests(TestCase):
    def setUp(self):
        self.ent, _ = Specialty.objects.get_or_create(slug="ent", defaults={"name": "ENT Specialist"})
        self.cardio, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiologist"})
        division, _ = Division.objects.get_or_create(slug="dhaka", defaults={"name": "Dhaka"})
        district, _ = District.objects.get_or_create(slug="dhaka", defaults={"name": "Dhaka", "division": division})
        self.hospital, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})

        self.ent_doc = Doctor.objects.create(
            name="Dr. ENT Approved", slug="dr-ent-approved",
            registration_id="BMDC-ENT-1", specialty=self.ent,
            hospital=self.hospital,
            degrees="MBBS, FCPS (ENT)", experience=10,
            status="approved", active=True,
        )
        self.pending_ent = Doctor.objects.create(
            name="Dr. ENT Pending", slug="dr-ent-pending",
            registration_id="BMDC-ENT-2", specialty=self.ent,
            hospital=self.hospital,
            status="pending", active=True,
        )
        self.cardio_doc = Doctor.objects.create(
            name="Dr. Cardio Approved", slug="dr-cardio-approved",
            registration_id="BMDC-CARDIO-1", specialty=self.cardio,
            hospital=self.hospital,
            degrees="MBBS, MD (Cardiology)", experience=12,
            status="approved", active=True,
        )

    def test_english_problem_search_returns_matching_approved_doctors(self):
        resp = self.client.get(reverse("home"), {"q": "sore throat"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Dr. ENT Approved")
        self.assertNotContains(resp, "Dr. ENT Pending")
        self.assertNotContains(resp, "Dr. Cardio Approved")

    def test_bangla_problem_search_returns_matching_approved_doctors(self):
        resp = self.client.get(reverse("home"), {"q": "গলা ব্যথা"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Dr. ENT Approved")
        self.assertNotContains(resp, "Dr. Cardio Approved")

    def test_no_matching_doctor_shows_clear_empty_state(self):
        resp = self.client.get(reverse("home"), {"q": "xyznonexistentproblem123"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Dr. ENT Approved")
        self.assertNotContains(resp, "Dr. Cardio Approved")
