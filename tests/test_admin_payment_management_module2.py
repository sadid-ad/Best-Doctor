from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Plan, PlanRequest, WooDoctorOrder
from care.models import Appointment, AppointmentPayment
from directory.models import Chamber, Doctor, Hospital, Specialty


class AdminPaymentManagementModule2Tests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="paymgr", email="paymgr@example.com", password="StrongPass!123",
            role="admin", is_staff=True, is_active=True, email_verified=True,
        )
        perms = Permission.objects.filter(
            codename__in=["view_appointment", "view_payment", "change_planrequest", "change_doctor"]
        )
        self.admin.user_permissions.add(*perms)

        spec, _ = Specialty.objects.get_or_create(slug="cardiology", defaults={"name": "Cardiology"})
        hosp, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})
        self.doctor = Doctor.objects.create(
            name="Dr. Tariq Hasan", slug="dr-tariq-hasan",
            registration_id="BMDC-PM-1", specialty=spec, hospital=hosp,
            status="approved", active=True,
        )
        self.chamber = Chamber.objects.create(
            doctor=self.doctor, name="Room 101", hospital=hosp,
            address="Dhaka", fee=500, active=True,
        )
        appt = Appointment.objects.create(
            chamber=self.chamber, start=timezone.now() + timedelta(days=1),
            name="Karim Mia", phone="+8801700000001", email="karim@example.com",
            fee=500, status="confirmed",
        )
        self.appt_pay = AppointmentPayment.objects.create(
            appointment=appt, amount=Decimal("500.00"), currency="BDT",
            status="settled", method="bkash", transaction_id="PAT-TXN-101",
            paid_at=timezone.now(), hold_until=timezone.now() + timedelta(minutes=15),
        )

        plan, _ = Plan.objects.get_or_create(
            code="standard", defaults={"label": "Standard", "monthly_usd": Decimal("1000.00"), "chamber_limit": 2}
        )
        req = PlanRequest.objects.create(
            doctor=self.doctor, plan=plan, months=1,
            quoted_usd=Decimal("1000.00"), status="pending",
        )
        self.doc_order = WooDoctorOrder.objects.create(
            request=req, order_id=8801, status="settled",
            transaction_id="DOC-TXN-202", amount=Decimal("1000.00"),
            currency="USD", payment_method="visa", paid_at=timezone.now(),
        )

    def test_patient_payments_search_and_filters(self):
        self.client.force_login(self.admin)
        url = reverse("admin-patient-payments")

        # Full name, partial name, exact transaction ID
        for q in ("Karim Mia", "Karim", "PAT-TXN-101"):
            resp = self.client.get(url, {"q": q})
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Karim Mia")
            self.assertContains(resp, "PAT-TXN-101")
            self.assertNotContains(resp, "DOC-TXN-202")

        # Filter by method + status + date
        resp = self.client.get(url, {
            "status": "settled", "method": "bkash", "date": timezone.localdate().isoformat()
        })
        self.assertContains(resp, "PAT-TXN-101")

        # Non-matching filter
        resp_empty = self.client.get(url, {"method": "nagad"})
        self.assertNotContains(resp_empty, "PAT-TXN-101")

    def test_doctor_payments_search_and_filters(self):
        self.client.force_login(self.admin)
        url = reverse("admin-doctor-payments")

        for q in ("Dr. Tariq Hasan", "Tariq", "DOC-TXN-202"):
            resp = self.client.get(url, {"q": q})
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Dr. Tariq Hasan")
            self.assertContains(resp, "DOC-TXN-202")
            self.assertNotContains(resp, "PAT-TXN-101")

        resp = self.client.get(url, {
            "status": "settled", "method": "visa", "date": timezone.localdate().isoformat()
        })
        self.assertContains(resp, "DOC-TXN-202")

        resp_empty = self.client.get(url, {"method": "rocket"})
        self.assertNotContains(resp_empty, "DOC-TXN-202")
