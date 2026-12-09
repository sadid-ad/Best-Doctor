from datetime import timedelta
from decimal import Decimal

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import PaymentGatewaySetting, Plan, PlanRequest, WooDoctorOrder
from care.models import Appointment, AppointmentPayment
from directory.models import Chamber, Doctor, Hospital, Specialty


class PaymentSettingsModule1Tests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="setadmin", email="setadmin@example.com", password="StrongPass!123",
            role="admin", is_staff=True, is_active=True, email_verified=True,
        )
        perms = Permission.objects.filter(codename__in=["change_payment", "view_payment"])
        self.admin.user_permissions.add(*perms)

        self.patient = User.objects.create_user(
            username="pat1", email="pat1@example.com", password="StrongPass!123",
            role="patient", is_active=True, email_verified=True,
        )
        spec, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiology"})
        hosp, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})
        self.doctor = Doctor.objects.create(
            name="Dr. Settings Test", slug="dr-settings-test",
            registration_id="BMDC-SET-1", specialty=spec, hospital=hosp,
            status="approved", active=True,
        )
        self.chamber = Chamber.objects.create(
            doctor=self.doctor, name="Room 1", hospital=hosp,
            address="Dhaka", fee=500, active=True,
        )
        self.appt = Appointment.objects.create(
            chamber=self.chamber, patient=self.patient,
            start=timezone.now() + timedelta(days=1),
            name="Pat One", phone="+8801700000001", fee=500, status="pending",
        )
        AppointmentPayment.objects.create(
            appointment=self.appt, amount=Decimal("500.00"), currency="BDT",
            status="pending", hold_until=timezone.now() + timedelta(minutes=15),
        )

    def test_admin_updates_payment_settings_and_propagates_to_checkout(self):
        self.client.force_login(self.admin)
        url = reverse("admin-payment-settings")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)

        post_resp = self.client.post(url, {
            "gw_bkash_account_name": "Best Doctor bKash",
            "gw_bkash_account_number": "01799999999",
            "gw_bkash_account_type": "Merchant",
            "gw_bkash_gateway_note": "Send payment",
            "gw_bkash_enabled": "on",
            "gw_nagad_account_name": "Best Doctor Nagad",
            "gw_nagad_account_number": "01888888888",
            "gw_nagad_account_type": "Merchant",
            "gw_nagad_enabled": "on",
            "gw_rocket_account_name": "Best Doctor Rocket",
            "gw_rocket_account_number": "01977777777",
            "gw_rocket_account_type": "Personal",
            # rocket disabled (not checked)
            "gw_visa_account_name": "Best Doctor Visa",
            "gw_visa_account_number": "MERCHANT-VISA-01",
            "gw_visa_account_type": "Gateway",
            "gw_visa_enabled": "on",
        })
        self.assertRedirects(post_resp, url)
        bkash = PaymentGatewaySetting.objects.get(code="bkash")
        self.assertEqual(bkash.account_number, "01799999999")
        self.assertTrue(bkash.enabled)
        self.assertFalse(PaymentGatewaySetting.objects.get(code="rocket").enabled)
        self.assertTrue(LogEntry.objects.filter(user=self.admin).exists())

        # Patient checkout reflects updated number and hides disabled Rocket
        self.client.force_login(self.patient)
        checkout_resp = self.client.get(reverse("appointment-checkout", args=[self.appt.pk]))
        self.assertEqual(checkout_resp.status_code, 200)
        self.assertContains(checkout_resp, "01799999999")
        self.assertNotContains(checkout_resp, "01977777777")

        # Doctor checkout also reflects updated number and hides disabled Rocket
        doc_user = User.objects.create_user(
            username="docpay1", email="docpay1@example.com", password="StrongPass!123",
            role="doctor", is_active=True, awaiting_activation=False,
        )
        self.doctor.owner = doc_user
        self.doctor.save(update_fields=["owner"])
        plan, _ = Plan.objects.get_or_create(
            code="standard", defaults={"label": "Standard", "monthly_usd": Decimal("1000.00"), "chamber_limit": 2}
        )
        req = PlanRequest.objects.create(
            doctor=self.doctor, plan=plan, months=1,
            quoted_usd=Decimal("1000.00"), status="pending",
        )
        WooDoctorOrder.objects.create(request=req, status="pending")
        self.client.force_login(doc_user)
        doc_checkout_resp = self.client.get(reverse("doctor-checkout"))
        self.assertEqual(doc_checkout_resp.status_code, 200)
        self.assertContains(doc_checkout_resp, "01799999999")
        self.assertNotContains(doc_checkout_resp, "01977777777")

    def test_unauthorized_user_cannot_access_payment_settings(self):
        self.client.force_login(self.patient)
        resp = self.client.get(reverse("admin-payment-settings"))
        self.assertEqual(resp.status_code, 403)
