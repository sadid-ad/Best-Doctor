from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from care.models import Appointment, AppointmentPayment
from directory.models import Chamber, Doctor, Hospital, Specialty


class AdminDoctorManagementModule2Tests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="docadmin", email="docadmin@example.com", password="StrongPass!123",
            role="admin", is_staff=True, is_active=True, email_verified=True,
        )
        perms = Permission.objects.filter(codename__in=["view_doctor", "change_doctor", "view_user"])
        self.admin.user_permissions.add(*perms)

        spec, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiology"})
        hosp, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})

        self.approved_doc = Doctor.objects.create(
            name="Dr. Existing Approved", slug="dr-existing-approved",
            review_email="existing@example.com", registration_id="BMDC-EX-1",
            specialty=spec, hospital=hosp, status="approved", active=True,
        )
        self.pending_doc = Doctor.objects.create(
            name="Dr. New Pending", slug="dr-new-pending",
            review_email="newpending@example.com", registration_id="BMDC-NEW-1",
            specialty=spec, hospital=hosp, status="pending", requested_plan="basic",
        )

    def test_existing_doctors_and_new_registrations_are_separated(self):
        self.client.force_login(self.admin)

        # New Doctor Registrations page shows only pending/inactive/rejected
        reg_resp = self.client.get(reverse("admin-doctor-registrations"))
        self.assertEqual(reg_resp.status_code, 200)
        self.assertContains(reg_resp, "Dr. New Pending")
        self.assertNotContains(reg_resp, "Dr. Existing Approved")

        # Search by name and email on New Doctor Registrations
        reg_search = self.client.get(reverse("admin-doctor-registrations"), {"q": "newpending@example.com"})
        self.assertContains(reg_search, "Dr. New Pending")

        # Existing Doctors page supports search by name & email
        doc_resp = self.client.get(reverse("admin-doctors"), {"q": "existing@example.com"})
        self.assertEqual(doc_resp.status_code, 200)
        self.assertContains(doc_resp, "Dr. Existing Approved")

    def test_existing_doctor_removal_preserves_history_and_hospital(self):
        self.client.force_login(self.admin)
        hospital = self.approved_doc.hospital
        chamber = Chamber.objects.create(
            doctor=self.approved_doc, name="Room 5", hospital=hospital,
            address="Dhaka", fee=600, active=True,
        )
        appt = Appointment.objects.create(
            chamber=chamber, start=timezone.now() + timedelta(days=1),
            name="Hist Patient", phone="+8801700000009", fee=600, status="confirmed",
        )
        pay = AppointmentPayment.objects.create(
            appointment=appt, amount=Decimal("600.00"), currency="BDT",
            status="settled", transaction_id="HIST-TXN-1",
            hold_until=timezone.now() + timedelta(minutes=15),
        )

        self.assertTrue(Doctor.public().filter(pk=self.approved_doc.pk).exists())
        resp = self.client.post(
            reverse("admin-doctor-moderate", args=[self.approved_doc.pk, "deactivate"])
        )
        self.assertIn(resp.status_code, (302, 200))

        self.approved_doc.refresh_from_db()
        self.assertFalse(self.approved_doc.active)
        self.assertFalse(Doctor.public().filter(pk=self.approved_doc.pk).exists())
        # Hospital and historical records preserved
        self.assertTrue(Hospital.objects.filter(pk=hospital.pk).exists())
        self.assertTrue(Appointment.objects.filter(pk=appt.pk).exists())
        self.assertTrue(AppointmentPayment.objects.filter(pk=pay.pk).exists())

    def test_admin_reject_preserves_registration_and_keeps_inactive(self):
        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse("admin-doctor-moderate", args=[self.pending_doc.pk, "reject"]),
            {"reason": "Incomplete documents"},
        )
        self.assertIn(resp.status_code, (302, 200))
        self.pending_doc.refresh_from_db()
        self.assertEqual(self.pending_doc.status, "rejected")
        self.assertFalse(Doctor.public().filter(pk=self.pending_doc.pk).exists())
