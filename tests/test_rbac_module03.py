from datetime import timedelta
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch

from accounts.models import PatientProfile, User
from accounts.rbac import ALLOWED_ROLES
from billing.models import PatientPlan, PatientSubscription, Plan, PlanRequest, Subscription
from billing.patients import features, is_premium_patient, reconcile_patient, submit_receipt
from care.models import Appointment
from directory.models import Chamber, Doctor, DoctorProfileCompletion, Schedule, Specialty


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

    def test_admin_doctor_workspace_permissions_and_drafts(self):
        profile_url = reverse("admin-doctor-detail", args=[self.doc_a.pk])
        account = User.objects.create_user(
            "draft-reg", "draft-reg@example.invalid", role="doctor", email_verified=True,
            phone="+8801712345678", onboarding_plan=Plan.objects.get(code="standard"),
        )
        account_url = reverse("admin-doctor-account", args=[account.pk])
        directory_url = reverse("admin-doctors")
        audit_url = reverse("admin-activity")
        actions = (
            reverse("admin-doctor-edit", args=[self.doc_a.pk]),
            reverse("admin-doctor-plan", args=[self.doc_a.pk]),
            reverse("admin-delete-doctor", args=[self.doc_a.pk]),
            reverse("admin-doctor-moderate", args=[self.doc_a.pk, "suspend"]),
            reverse("admin-doctor-account-action", args=[account.pk, "deactivate"]),
        )
        self.assertEqual(self.client.get(directory_url).status_code, 302)
        for user in (self.patient_a, self.doc_user_a):
            self.client.force_login(user)
            for url in (directory_url, account_url, profile_url, audit_url):
                self.assertEqual(self.client.get(url).status_code, 403)
            for url in actions:
                self.assertEqual(self.client.post(url).status_code, 403)

        reader = User.objects.create_user("admin-reader", "reader@example.invalid", role="admin", is_staff=True)
        reader.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="directory", codename__in=("view_doctor", "delete_doctor"),
        ))
        self.client.force_login(reader)
        self.assertNotContains(self.client.get(directory_url), account.email)
        self.assertEqual(self.client.get(profile_url).status_code, 200)
        self.assertEqual(self.client.get(account_url).status_code, 403)
        self.assertEqual(self.client.get(audit_url).status_code, 403)
        for url in actions:
            self.assertEqual(self.client.post(url).status_code, 403)

        draft = DoctorProfileCompletion(owner=account, details={
            "address": {"present_address": "Present draft address", "permanent_address": "Permanent draft address"},
            "professional": {"bmdc": "DRAFT-BMDC", "degrees": "Draft degree"},
        })
        with patch.object(DoctorProfileCompletion._meta.get_field("certificate"), "storage", InMemoryStorage()):
            draft.certificate.save("certificate.pdf", ContentFile(b"private document"))
            download = reverse("doctor-profile-upload", args=[draft.pk, "certificate"])
            self.assertEqual(self.client.get(download).status_code, 403)
            self.client.force_login(self.admin_user)
            page = self.client.get(account_url)
            for value in (account.email, account.phone, "Present draft address", "Permanent draft address", "DRAFT-BMDC", download):
                self.assertContains(page, value)
            self.assertEqual(self.client.get(download)["Cache-Control"], "private, no-store")
            self.assertContains(self.client.get(directory_url, {"plan": "standard", "status": "onboarding"}), account.email)

        for action in ("deactivate", "reactivate", "delete"):
            url = reverse("admin-doctor-account-action", args=[account.pk, action])
            self.assertEqual(self.client.post(url).status_code, 302)
            if action != "delete":
                account.refresh_from_db()
                self.assertEqual(account.is_active, action == "reactivate")
        self.assertFalse(User.objects.filter(pk=account.pk).exists())
        self.assertTrue(LogEntry.objects.filter(user=self.admin_user, change_message="doctor_deleted", object_id=account.pk).exists())

    def test_admin_doctor_lifecycle_subscription_filters_and_audit(self):
        Doctor.objects.filter(pk=self.doc_a.pk).update(status="pending")
        self.client.force_login(self.admin_user)
        self.client.get("/language/en/")
        directory_url = reverse("admin-doctors")
        detail_url = reverse("admin-doctor-detail", args=[self.doc_a.pk])
        self.assertContains(self.client.get(directory_url, {"status": "pending", "plan": "basic"}), self.doc_a.name)
        approve_url = reverse("admin-doctor-moderate", args=[self.doc_a.pk, "approve"])
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin_user)
        self.assertEqual(csrf_client.post(approve_url).status_code, 403)
        self.assertEqual(self.client.get(approve_url).status_code, 405)
        for action, status, public, verified in (
            ("approve", "approved", True, True), ("unverify", "approved", True, False),
            ("verify", "approved", True, True), ("suspend", "suspended", False, True),
            ("reactivate", "approved", True, True),
        ):
            url = reverse("admin-doctor-moderate", args=[self.doc_a.pk, action])
            self.assertRedirects(self.client.post(url, {"return_to": "doctor"}), detail_url)
            self.doc_a.refresh_from_db()
            self.assertEqual((self.doc_a.status, self.doc_a.verified), (status, verified))
            self.assertEqual(Doctor.public().filter(pk=self.doc_a.pk).exists(), public)
            self.assertContains(self.client.get(directory_url, {"status": status}), self.doc_a.name)

        edit = reverse("admin-doctor-edit", args=[self.doc_a.pk])
        self.assertRedirects(self.client.post(edit, {"name": "Updated Alpha", "specialty": self.spec.pk}), detail_url)
        self.assertContains(self.client.get(detail_url), "Updated Alpha")
        plan_url = reverse("admin-doctor-plan", args=[self.doc_a.pk])
        self.assertRedirects(self.client.post(plan_url, {"plan": Plan.objects.get(code="basic").pk, "months": 1}), detail_url)
        request = PlanRequest.objects.get(doctor=self.doc_a, status="pending")
        self.assertEqual(self.client.post(f"/operations/billing-requests/{request.pk}/", {"decision": "process"}).status_code, 302)
        self.assertTrue(Subscription.active().filter(doctor=self.doc_a, plan__code="basic").exists())
        self.assertContains(self.client.get(detail_url), "Requested a doctor plan change")
        self.assertContains(self.client.get(detail_url), "Settled a billing request")

        Doctor.objects.filter(pk=self.doc_b.pk).update(status="pending", requested_plan="pro")
        reject = reverse("admin-doctor-moderate", args=[self.doc_b.pk, "reject"])
        self.assertEqual(self.client.post(reject, {"reason": "Unable to verify this listing."}).status_code, 302)
        self.assertContains(self.client.get(directory_url, {"status": "rejected", "plan": "pro"}), self.doc_b.name)
        self.assertFalse(Doctor.public().filter(pk=self.doc_b.pk).exists())
        delete = reverse("admin-delete-doctor", args=[self.doc_b.pk])
        self.assertEqual(self.client.post(delete).status_code, 302)
        self.assertFalse(Doctor.objects.filter(pk=self.doc_b.pk).exists())
        self.assertContains(self.client.get(reverse("admin-activity")), "Deleted a doctor")
        self.assertTrue(LogEntry.objects.filter(user=self.admin_user, change_message="billing_request_process").exists())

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
        booking_url = f"/doctor/{self.doc_a.slug}/book/"
        slots_url = f"/chambers/{self.chamber_a.pk}/slots/?date={self.slot.date().isoformat()}"
        self.assertEqual(self.client.get(booking_url).status_code, 200)
        self.assertEqual(self.client.get(slots_url).status_code, 403)

        plan = PatientPlan.objects.create(
            label="Gold 30d", price_bdt=300, days=30, instructions="bKash"
        )
        pay = submit_receipt(self.patient_a, plan, "bKash", "TXN-M3-100")
        reconcile_patient(pay.pk, self.admin_user, "settled", 300)

        self.assertTrue(is_premium_patient(self.patient_a))
        self.assertIn("booking", features(self.patient_a))
        self.assertEqual(self.client.get(booking_url).status_code, 200)
        self.assertEqual(self.client.get(slots_url).status_code, 200)

        # Expired subscription loses Premium access automatically
        PatientSubscription.objects.filter(payment=pay).update(
            expires=timezone.now() - timedelta(minutes=1)
        )
        self.assertFalse(is_premium_patient(self.patient_a))
        self.assertEqual(features(self.patient_a), set())
        self.assertEqual(self.client.get(booking_url).status_code, 200)
        self.assertEqual(self.client.get(slots_url).status_code, 403)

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
