from datetime import timedelta
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import PatientProfile, User
from accounts.rbac import ALLOWED_ROLES
from billing.models import PatientPlan, PatientSubscription
from billing.patients import features, is_premium_patient, reconcile_patient, submit_receipt
from care.models import Appointment
from directory.models import Chamber, Doctor, Schedule, Specialty


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class Module03RBACTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spec, _ = Specialty.objects.get_or_create(
            slug="neurology",
            defaults={"name": "Neurology", "name_bn": "নিউরোলজি"},
        )
        cls.patient_a = User.objects.create_user(
            "pat_a", "pat_a@example.invalid", "StrongPass-301!", role="patient"
        )
        cls.patient_b = User.objects.create_user(
            "pat_b", "pat_b@example.invalid", "StrongPass-302!", role="patient"
        )
        cls.doc_user_a = User.objects.create_user(
            "doc_a", "doc_a@example.invalid", "StrongPass-303!", role="doctor"
        )
        cls.doc_user_b = User.objects.create_user(
            "doc_b", "doc_b@example.invalid", "StrongPass-304!", role="doctor"
        )
        cls.admin_user = User.objects.create_superuser(
            "adm_3", "adm_3@example.invalid", "StrongPass-305!"
        )
        cls.doc_a = Doctor.objects.create(
            owner=cls.doc_user_a,
            name="Dr. Alpha",
            slug="dr-alpha-m3",
            specialty=cls.spec,
            status="approved",
            verified=True,
        )
        cls.doc_b = Doctor.objects.create(
            owner=cls.doc_user_b,
            name="Dr. Beta",
            slug="dr-beta-m3",
            specialty=cls.spec,
            status="approved",
            verified=True,
        )
        cls.chamber_a = Chamber.objects.create(
            doctor=cls.doc_a, name="Chamber A", address="Dhaka", fee=500
        )
        cls.chamber_b = Chamber.objects.create(
            doctor=cls.doc_b, name="Chamber B", address="Dhaka", fee=700
        )
        cls.slot = (timezone.localtime() + timedelta(days=2)).replace(
            hour=11, minute=0, second=0, microsecond=0
        )
        Schedule.objects.create(
            chamber=cls.chamber_a, weekday=cls.slot.weekday(), opens="09:00", closes="13:00"
        )

    def test_only_three_application_roles_exist(self):
        self.assertEqual(set(ALLOWED_ROLES), {"admin", "doctor", "patient"})
        self.assertEqual(
            {choice[0] for choice in User.ROLE_CHOICES},
            {"admin", "doctor", "patient"},
        )
        with self.assertRaises(CommandError):
            call_command("set_staff_role", "pat_a", "moderator")

    def test_patient_profile_created_automatically(self):
        self.assertTrue(PatientProfile.objects.filter(user=self.patient_a).exists())
        self.assertFalse(PatientProfile.objects.filter(user=self.doc_user_a).exists())

    def test_patient_cannot_access_doctor_or_admin_routes(self):
        self.client.force_login(self.patient_a)
        self.assertIn(self.client.get("/dashboard/profile/").status_code, (403, 404))
        self.assertIn(self.client.get("/dashboard/chambers/").status_code, (403, 404))
        self.assertIn(self.client.get("/dashboard/leave/").status_code, (403, 404))
        self.assertEqual(self.client.get("/operations/").status_code, 302)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_doctor_ownership_and_no_subscription_required(self):
        self.client.force_login(self.doc_user_a)
        self.assertEqual(self.client.get("/dashboard/chambers/").status_code, 200)
        self.assertEqual(self.client.get("/dashboard/profile/").status_code, 200)
        self.assertEqual(self.client.get("/dashboard/leave/").status_code, 200)
        # Cannot edit another doctor's chamber
        self.assertEqual(
            self.client.get(f"/dashboard/chambers/{self.chamber_b.pk}/").status_code, 404
        )
        # Cannot access admin/operations
        self.assertEqual(self.client.get("/operations/").status_code, 302)

    def test_free_vs_premium_membership_and_expiry(self):
        self.assertFalse(is_premium_patient(self.patient_a))
        self.assertEqual(features(self.patient_a), set())

        self.client.force_login(self.patient_a)
        self.assertEqual(
            self.client.get(f"/doctor/{self.doc_a.slug}/book/").status_code, 403
        )

        plan = PatientPlan.objects.create(
            label="Gold 30d", price_bdt=300, days=30, instructions="bKash"
        )
        pay = submit_receipt(self.patient_a, plan, "bKash", "TXN-M3-100")
        reconcile_patient(pay.pk, self.admin_user, "settled", 300)

        self.assertTrue(is_premium_patient(self.patient_a))
        self.assertIn("booking", features(self.patient_a))
        self.assertEqual(
            self.client.get(f"/doctor/{self.doc_a.slug}/book/").status_code, 200
        )

        # Expired subscription loses Premium access automatically
        PatientSubscription.objects.filter(payment=pay).update(
            expires=timezone.now() - timedelta(minutes=1)
        )
        self.assertFalse(is_premium_patient(self.patient_a))
        self.assertEqual(
            self.client.get(f"/doctor/{self.doc_a.slug}/book/").status_code, 403
        )

    def test_appointment_and_review_object_ownership(self):
        appt = Appointment.objects.create(
            patient=self.patient_a,
            chamber=self.chamber_a,
            start=self.slot,
            consultation="In-Clinic Visit",
            visit="New patient",
            name="Patient A",
            phone="01700000001",
            fee=500,
            status="pending",
        )
        # Patient B cannot cancel Patient A's appointment
        self.client.force_login(self.patient_b)
        self.client.post(f"/appointments/{appt.pk}/cancelled/")
        appt.refresh_from_db()
        self.assertEqual(appt.status, "pending")

        # Doctor B cannot confirm Doctor A's appointment
        self.client.force_login(self.doc_user_b)
        self.client.post(f"/appointments/{appt.pk}/confirmed/")
        appt.refresh_from_db()
        self.assertEqual(appt.status, "pending")

        # Patient B cannot review Doctor A without completed appointment
        self.client.force_login(self.patient_b)
        self.assertEqual(
            self.client.get(f"/doctor/{self.doc_a.slug}/review/").status_code, 403
        )
