import base64
import hashlib
import hmac
import json
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.parse import urlsplit

from PIL import Image
from django.core import mail
from django.core.management import call_command
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import PatientPlan, PatientSubscription, Subscription
from billing.patients import reconcile_patient, submit_receipt
from care.channels import ChannelResult
from care.models import Appointment, Notification, NotificationDelivery, NotificationPreference
from care.notifications import dispatch_queued
from directory.models import Department, District, Division, Doctor, DoctorProfileCompletion, Specialty, Upazila


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    WOO_STORE_URL="https://store.example.invalid", WOO_KEY="test-key", WOO_SECRET="test-secret",
    WOO_WEBHOOK_SECRET="workflow-test", WOO_PAYMENT_METHODS={"stripe"},
    WOO_DOCTOR_PRODUCTS={"standard": "4", "pro": "5"}, WOO_APPOINTMENT_PRODUCT_ID="6",
)
class NotificationWorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("operator", "admin@example.invalid", "A-merely-test-password-42")
        self.staff = Client()
        self.staff.force_login(self.admin)
        division = Division.objects.create(name="Division", slug="notification-division")
        self.district = District.objects.create(name="District", slug="notification-district", division=division)
        self.city = Upazila.objects.create(name="City", slug="notification-city", district=self.district)
        self.specialty = Specialty.objects.get(slug="neurology")
        self.department = self.specialty.department or Department.objects.get(slug="neurosciences")
        self.slot = (timezone.localtime() + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
        storage = InMemoryStorage()
        for model, fields in (
            (DoctorProfileCompletion, ("portrait", "certificate", "registration_certificate", "supporting_documents")),
            (Doctor, ("photo",)),
        ):
            for name in fields:
                field = model._meta.get_field(name)
                patcher = patch.object(field, "storage", storage)
                patcher.start()
                self.addCleanup(patcher.stop)

    def create_profile(self, code, label):
        client = Client()
        email = f"{label}@example.invalid"
        password = "Test-doctor-password-567!"
        self.assertEqual(client.post(reverse("doctor-join"), {
            "full_name": f"Clinician {label}", "email": email, "phone": "+8801712345678",
            "password1": password, "password2": password,
        }).status_code, 302)
        activation = urlsplit(mail.outbox[-1].body.split()[-1]).path
        self.assertEqual(client.get(activation).status_code, 302)
        self.assertRedirects(client.post(reverse("doctor-login"), {"username": email, "password": password}),
                             reverse("doctor-onboarding"), fetch_redirect_response=False)
        self.assertEqual(client.post(reverse("doctor-onboarding"), {"plan": code}).status_code, 302)
        portrait = BytesIO()
        Image.new("RGB", (30, 30)).save(portrait, "JPEG")

        def pdf():
            return SimpleUploadedFile("certificate.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF", "application/pdf")

        forms = {
            "personal": {"name": f"Clinician {label}", "birth_date": "1980-01-01", "gender": "Other",
                         "portrait": SimpleUploadedFile("portrait.jpg", portrait.getvalue(), "image/jpeg")},
            "professional": {"registration_id": f"TEST-{label}", "degrees": "MBBS", "qualifications": "Neurology",
                             "specialty": self.specialty.pk, "department": self.department.pk, "experience": 10, "about": "Clinical biography"},
            "address": {"present_address": "Private address", "permanent_address": "Private address",
                        "district": self.district.pk, "city": self.city.pk, "postal_code": "1200"},
            "practice": {"fee": 700, "days": [self.slot.weekday()], "opens": "09:00", "closes": "13:00",
                         "languages": "Bangla", "clinic": "Clinic", "clinic_address": "Clinic Street"},
            "documents": {"certificate": pdf(), "registration_certificate": pdf()},
        }
        for step, data in forms.items():
            self.assertEqual(client.post(reverse("doctor-profile-step", args=[step]), {**data, "action": "next"}).status_code, 302, step)
        self.assertEqual(client.post(reverse("doctor-profile-step", args=["review"]), {"consent": "on"}).status_code, 302)
        doctor = Doctor.objects.get(owner__email=email)
        self.assertEqual(client.get(doctor.get_absolute_url()).status_code, 404)
        return client, doctor

    def pay(self, client, path, order_id, amount, currency, fail_first=False):
        order = {"id": order_id, "status": "pending", "total": amount, "currency": currency,
                 "payment_url": f"https://store.example.invalid/order-pay/{order_id}"}
        with patch("billing.woocommerce.request_order", return_value=order):
            self.assertEqual(client.post(path)["Location"], order["payment_url"])
        raw = json.dumps({"id": order_id}).encode()
        signature = base64.b64encode(hmac.new(b"workflow-test", raw, hashlib.sha256).digest()).decode()
        hook = reverse("woocommerce-webhook")
        self.assertEqual(client.post(hook, raw, content_type="application/json").status_code, 403)
        headers = {"HTTP_X_WC_WEBHOOK_TOPIC": "order.updated", "HTTP_X_WC_WEBHOOK_SIGNATURE": signature}
        if fail_first:
            with patch("billing.woocommerce.request_order", return_value={**order, "status": "failed"}):
                self.assertEqual(client.post(hook, raw, content_type="application/json", **headers).status_code, 204)
        remote = {**order, "status": "processing", "transaction_id": f"workflow-{order_id}",
                  "payment_method": "stripe", "date_paid_gmt": timezone.now().isoformat()}
        with patch("billing.woocommerce.request_order", return_value=remote):
            for _ in range(2):
                self.assertEqual(client.post(hook, raw, content_type="application/json", **headers).status_code, 204)

    def test_registration_to_paid_appointment_and_notifications(self):
        patient_client = Client()
        password = "Test-patient-password-456!"
        self.assertEqual(patient_client.post(reverse("patient-signup"), {
            "full_name": "Patient Example", "username": "patient-example", "email": "patient@example.invalid",
            "phone": "+8801712345679", "gender": "Male", "password1": password, "password2": password, "terms": "on",
        }).status_code, 302)
        self.assertEqual(patient_client.post(reverse("login"), {"username": "patient-example", "password": password}).status_code, 302)
        patient = User.objects.get(username="patient-example")
        plan = PatientPlan.objects.create(label="Patient membership", price_bdt=250, days=30)
        receipt = submit_receipt(patient, plan, "Bank", "workflow-receipt")
        reconcile_patient(receipt.pk, self.admin, "settled", 250)

        for number, (code, price) in enumerate((("basic", ""), ("standard", "1000.00"), ("pro", "1500.00")), 100):
            doctor_client, doctor = self.create_profile(code, code)
            document = reverse("doctor-profile-upload", args=[doctor.profile_completion.pk, "certificate"])
            self.assertEqual(patient_client.get(document).status_code, 403)
            self.assertEqual(self.staff.get(document).status_code, 200)
            approval = reverse("admin-doctor-moderate", args=[doctor.pk, "approve"])
            if price:
                self.assertEqual(self.staff.post(approval).status_code, 404)
                self.pay(doctor_client, reverse("doctor-checkout"), number, price, "USD", fail_first=True)
                self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
            self.assertEqual(self.staff.post(approval).status_code, 302)
            self.assertTrue(Doctor.public().filter(pk=doctor.pk).exists())
            self.assertTrue(Subscription.active().filter(doctor=doctor, plan__code=code).exists())
            self.assertTrue(Notification.objects.filter(user=doctor.owner, event="profile_approved").exists())

        _, rejected = self.create_profile("basic", "rejected")
        self.staff.post(reverse("admin-doctor-moderate", args=[rejected.pk, "reject"]))
        self.assertTrue(Notification.objects.filter(user=rejected.owner, event="profile_rejected").exists())
        self.assertFalse(Doctor.public().filter(pk=rejected.pk).exists())
        self.assertEqual(patient_client.get(doctor.get_absolute_url()).status_code, 200)
        search = patient_client.get("/diseases/", {"q": "Headache"})
        self.assertIn(doctor.pk, [row.pk for row in search.context["page"]])
        search_with_quote = patient_client.get("/doctors/", {"q": "Clinician pro'"})
        self.assertEqual(search_with_quote.context["page"].paginator.count, 0)

        chamber = doctor.chambers.get()
        path = reverse("book-appointment", args=[doctor.slug])
        self.assertEqual(patient_client.get(path, {"chamber": chamber.pk, "date": self.slot.date().isoformat(), "time": "10:00"}).context["step"], 4)
        data = {"chamber": chamber.pk, "start": self.slot.isoformat(), "consultation": "In-Clinic Visit",
                "visit": "New patient", "name": "Patient Example", "email": patient.email,
                "phone": patient.phone, "message": "Consultation"}
        quote = patient_client.post(path, {**data, "action": "review"}).context["quote"]
        self.assertEqual(patient_client.post(path, {**data, "action": "pay", "quote": quote}).status_code, 302)
        self.assertEqual(patient_client.post(path, {**data, "action": "pay", "quote": quote}).status_code, 200)
        self.assertEqual(Appointment.objects.count(), 1)
        appointment = Appointment.objects.get()
        self.assertTrue(Notification.objects.filter(user=doctor.owner, event="appointment_booked").exists())
        self.pay(patient_client, reverse("appointment-checkout", args=[appointment.pk]), 200, "700.00", "BDT")
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, "confirmed")
        self.assertEqual(Notification.objects.filter(user=patient, event="appointment_confirmed").count(), 1)
        self.assertTrue(Notification.objects.filter(user=self.admin, event="payment_failed").exists())
        self.assertTrue(Notification.objects.filter(user=self.admin, event="appointment_booked").exists())
        self.assertTrue(Notification.objects.filter(user=doctor.owner, event="appointment_confirmed").exists())
        doctor_client.post(f"/appointments/{appointment.pk}/cancelled/")
        self.assertTrue(Notification.objects.filter(user=self.admin, event="doctor_cancelled").exists())
        self.assertEqual(patient_client.get(reverse("notification-admin")).status_code, 403)
        patient_client.get("/language/en/")
        self.assertContains(patient_client.get(reverse("notification-inbox")), "Notifications")
        self.staff.post(reverse("admin-doctor-moderate", args=[doctor.pk, "suspend"]))
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
        self.staff.post(reverse("admin-delete-doctor", args=[doctor.pk]))
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        self.assertTrue(Notification.objects.filter(user=self.admin, event="account_activity").exists())

    def test_patient_subscription_reminders_are_queued_once(self):
        patient = User.objects.create_user("member", "member@example.invalid")
        plan = PatientPlan.objects.create(label="Weekly membership", price_bdt=250, days=7)
        receipt = submit_receipt(patient, plan, "Bank", "weekly-receipt")
        reconcile_patient(receipt.pk, self.admin, "settled", 250)
        term = PatientSubscription.objects.get(payment=receipt)
        notices = Notification.objects.filter(user=patient)

        for _ in range(2):
            call_command("notify_patients", stdout=StringIO())
        reminder = notices.get(event="subscription_expiring")
        self.assertIn(timezone.localdate(term.expires).isoformat(), reminder.message)

        term.expires = timezone.now()
        term.save(update_fields=["expires"])
        for _ in range(2):
            call_command("notify_patients", stdout=StringIO())
        self.assertEqual(notices.filter(event="subscription_expired").count(), 1)
        self.assertEqual(notices.filter(event="subscription_expiring").count(), 1)

    def test_notification_delivery_preferences_permissions_and_escaping(self):
        from care.notifications import notify

        patient = User.objects.create_user("recipient", "recipient@example.invalid", phone="+8801712345678", phone_verified=True)
        NotificationPreference.objects.create(user=patient, email=False)
        row = notify(patient, "<b>Plain text notice</b>", key="security-example")
        notify(patient, "Duplicate", key="security-example")
        self.assertEqual(Notification.objects.filter(user=patient).count(), 1)
        ok = ChannelResult(True, "whatsapp")
        failed = ChannelResult(False, "sms", "provider secret must never be displayed")
        with patch("care.notifications.WhatsAppBusinessClient.is_configured", return_value=True), patch(
            "care.notifications.WhatsAppBusinessClient.send_notification", return_value=ok
        ), patch("care.notifications.SMSClient.is_configured", return_value=True), patch(
            "care.notifications.SMSClient.send_sms", return_value=failed
        ):
            dispatch_queued()
        self.assertEqual(dict(row.deliveries.values_list("channel", "status")), {"email": "skipped", "whatsapp": "sent", "sms": "failed"})
        self.assertNotIn("secret", NotificationDelivery.objects.get(notification=row, channel="sms").error)
        inbox = Client(enforce_csrf_checks=True)
        inbox.force_login(patient)
        page = inbox.get(reverse("notification-inbox"))
        self.assertContains(page, "&lt;b&gt;Plain text notice&lt;/b&gt;")
        self.assertEqual(inbox.post(reverse("notification-read", args=[row.pk])).status_code, 403)
        self.assertEqual(inbox.post(reverse("notification-read", args=[row.pk]), {
            "csrfmiddlewaretoken": inbox.cookies["csrftoken"].value,
        }).status_code, 302)
        row.refresh_from_db()
        self.assertIsNotNone(row.read_at)
        self.assertContains(self.staff.get(reverse("notification-admin"), {"state": "failed", "event": "general"}), "Plain text notice")
