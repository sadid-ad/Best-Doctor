from datetime import time, timedelta

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from directory.models import Chamber, Doctor, Hospital, Schedule, Specialty


class DoctorProfileE2ETests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="profadmin", email="profadmin@example.com", password="StrongPass!123",
            role="admin", is_staff=True, is_active=True, email_verified=True,
        )
        perms = Permission.objects.filter(codename__in=["view_doctor", "change_doctor", "view_user"])
        self.admin.user_permissions.add(*perms)

        self.specialty, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiology"})
        self.hospital, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})

    def test_doctor_profile_approval_edit_and_visibility(self):
        # 1. Sample doctor profile displays
        sample_doc = Doctor.objects.create(
            name="Dr. Sample Cardio", slug="dr-sample-cardio",
            registration_id="BMDC-SMP-1", specialty=self.specialty,
            hospital=self.hospital, degrees="MBBS, MD",
            about="Sample demonstration biography.", experience=8,
            status="approved", active=True, verified=True,
        )
        sample_resp = self.client.get(sample_doc.get_absolute_url())
        self.assertEqual(sample_resp.status_code, 200)
        self.assertContains(sample_resp, "Dr. Sample Cardio")
        self.assertContains(sample_resp, "Sample demonstration biography.")

        # 2. Newly registered pending doctor is NOT publicly visible
        doc_user = User.objects.create_user(
            username="newdoc1", email="newdoc1@example.com", password="StrongPass!123",
            role="doctor", is_active=True, awaiting_activation=False,
        )
        new_doc = Doctor.objects.create(
            owner=doc_user, name="Dr. Newly Registered", slug="dr-newly-registered",
            review_email="newdoc1@example.com", registration_id="BMDC-NEW-99",
            specialty=self.specialty, hospital=self.hospital,
            degrees="MBBS", experience=5, status="pending", requested_plan="basic",
            consultation_types=["In-Clinic Visit"],
        )
        chamber = Chamber.objects.create(
            doctor=new_doc, name="Room 12", hospital=self.hospital,
            address="Dhaka", fee=700, active=True,
        )
        Schedule.objects.create(
            chamber=chamber, weekday=(timezone.localdate() + timedelta(days=1)).weekday(),
            opens=time(10, 0), closes=time(12, 0),
        )
        self.assertEqual(self.client.get(new_doc.get_absolute_url()).status_code, 404)

        # 3. Admin approves doctor -> individual profile becomes live
        self.client.force_login(self.admin)
        self.client.post(reverse("admin-doctor-moderate", args=[new_doc.pk, "approve"]))
        new_doc.refresh_from_db()
        self.assertEqual(new_doc.status, "approved")

        self.client.logout()
        live_resp = self.client.get(new_doc.get_absolute_url())
        self.assertEqual(live_resp.status_code, 200)
        self.assertContains(live_resp, "Dr. Newly Registered")
        self.assertContains(live_resp, reverse("book-appointment", args=[new_doc.slug]))

        # 4. Admin updates biography, qualifications, and experience -> reflected on public profile
        self.client.force_login(self.admin)
        self.client.post(reverse("admin-doctor-edit", args=[new_doc.pk]), {
            "name": "Dr. Newly Registered",
            "degrees": "MBBS, FCPS (Cardiology)",
            "qualifications": "Fellowship in Interventional Cardiology",
            "experience": "11",
            "about": "Updated senior cardiologist biography.",
            "specialty": self.specialty.pk,
            "hospital": self.hospital.pk,
            "registration_id": "BMDC-NEW-99",
            "consultation_types": ["In-Clinic Visit"],
        })

        self.client.logout()
        updated_resp = self.client.get(new_doc.get_absolute_url())
        self.assertEqual(updated_resp.status_code, 200)
        self.assertContains(updated_resp, "Updated senior cardiologist biography.")
        self.assertContains(updated_resp, "MBBS, FCPS (Cardiology)")
        self.assertContains(updated_resp, "11")
