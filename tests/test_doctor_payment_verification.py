from decimal import Decimal

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Payment, Plan, PlanRequest, Subscription, WooDoctorOrder
from directory.models import District, Division, Doctor, Hospital, Specialty


class DoctorPaymentVerificationTests(TestCase):
    def setUp(self):
        self.specialty, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiology"})
        division, _ = Division.objects.get_or_create(slug="dhaka", defaults={"name": "Dhaka"})
        self.district, _ = District.objects.get_or_create(
            slug="dhaka", defaults={"name": "Dhaka", "division": division}
        )
        self.hospital, _ = Hospital.objects.get_or_create(
            slug="dhaka-medical", defaults={"name": "Dhaka Medical"}
        )
        self.basic_plan, _ = Plan.objects.get_or_create(
            code="basic", defaults={"label": "Basic", "monthly_usd": Decimal("0"), "chamber_limit": 1}
        )
        self.standard_plan, _ = Plan.objects.get_or_create(
            code="standard", defaults={"label": "Standard", "monthly_usd": Decimal("1000.00"), "chamber_limit": 2}
        )
        self.admin = User.objects.create_user(
            username="payadmin", email="payadmin@example.com", password="StrongPass!123",
            role="admin", is_staff=True, is_active=True, email_verified=True,
        )
        perms = Permission.objects.filter(
            codename__in=["change_planrequest", "add_subscription", "add_payment", "change_doctor", "view_payment"]
        )
        self.admin.user_permissions.add(*perms)

    def _create_paid_doctor(self, suffix="1"):
        user = User.objects.create_user(
            username=f"doc{suffix}", email=f"doc{suffix}@example.com", password="StrongPass!123",
            role="doctor", phone="+8801711111111", is_active=True, awaiting_activation=False,
            onboarding_plan=self.standard_plan,
        )
        doctor = Doctor.objects.create(
            owner=user, name=f"Dr. Test {suffix}", slug=f"dr-test-{suffix}",
            review_name=f"Dr. Test {suffix}", review_email=user.email,
            registration_id=f"BMDC-{suffix}", specialty=self.specialty,
            hospital=self.hospital, status="inactive", requested_plan="standard",
        )
        req = PlanRequest.objects.create(
            doctor=doctor, plan=self.standard_plan, months=1,
            quoted_usd=Decimal("1000.00"), status="pending",
        )
        order = WooDoctorOrder.objects.create(
            request=req, order_id=1000 + int(suffix), status="settled",
            transaction_id=f"TXN-{suffix}", amount=Decimal("1000.00"),
            currency="USD", payment_method="card", paid_at=timezone.now(),
        )
        return user, doctor, req, order

    def test_admin_accept_approves_doctor_and_activates_subscription(self):
        user, doctor, req, order = self._create_paid_doctor("1")
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())

        self.client.force_login(self.admin)
        resp = self.client.get(reverse("admin-payments"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, doctor.review_email)
        self.assertContains(resp, "TXN-1")

        post_resp = self.client.post(
            reverse("admin-doctor-payment-verify", args=[order.pk, "accept"])
        )
        self.assertRedirects(post_resp, reverse("admin-payments"))

        doctor.refresh_from_db()
        req.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual(doctor.status, "approved")
        self.assertTrue(doctor.verified)
        self.assertTrue(doctor.active)
        self.assertTrue(user.is_active)
        self.assertEqual(req.status, "processed")
        self.assertTrue(Subscription.objects.filter(doctor=doctor, plan=self.standard_plan).exists())
        self.assertTrue(Payment.objects.filter(reference="TXN-1", status="settled").exists())
        self.assertTrue(Doctor.public().filter(pk=doctor.pk).exists())

    def test_admin_reject_preserves_registration_and_allows_resubmission(self):
        user, doctor, req, order = self._create_paid_doctor("2")
        self.client.force_login(self.admin)

        post_resp = self.client.post(
            reverse("admin-doctor-payment-verify", args=[order.pk, "reject"])
        )
        self.assertRedirects(post_resp, reverse("admin-payments"))

        order.refresh_from_db()
        req.refresh_from_db()
        doctor.refresh_from_db()
        self.assertEqual(order.status, "failed")
        self.assertEqual(req.status, "pending")
        self.assertEqual(doctor.status, "inactive")
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())

        # Doctor can still access checkout to retry payment
        self.client.force_login(user)
        checkout_resp = self.client.get(reverse("doctor-checkout"))
        self.assertEqual(checkout_resp.status_code, 200)
        self.assertContains(checkout_resp, "পেমেন্ট সম্পন্ন হয়নি")

    def test_basic_free_plan_has_no_paid_checkout(self):
        user = User.objects.create_user(
            username="docbasic", email="docbasic@example.com", password="StrongPass!123",
            role="doctor", phone="+8801711111112", is_active=True, awaiting_activation=False,
            onboarding_plan=self.basic_plan,
        )
        Doctor.objects.create(
            owner=user, name="Dr. Basic Free", slug="dr-basic-free",
            review_name="Dr. Basic Free", review_email=user.email,
            registration_id="BMDC-BASIC", specialty=self.specialty,
            hospital=self.hospital, status="pending", requested_plan="basic",
        )
        self.client.force_login(user)
        resp = self.client.get(reverse("doctor-checkout"))
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(WooDoctorOrder.objects.filter(request__doctor__owner=user).exists())

    def test_unauthorized_user_cannot_verify_payment(self):
        user, _doctor, _req, order = self._create_paid_doctor("3")
        self.client.force_login(user)
        resp = self.client.post(
            reverse("admin-doctor-payment-verify", args=[order.pk, "accept"])
        )
        self.assertEqual(resp.status_code, 403)
