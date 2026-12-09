import base64
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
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
from billing.models import PatientPlan, PatientSubscription, Plan, PlanRequest, Subscription, WooDoctorOrder, WooDoctorPaymentEvent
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

    def chamber_data(self, number=0):
        return {"fee": 700 + number * 100, "days": [self.slot.weekday()],
                "opens": "09:00", "closes": "13:00", "languages": "Bangla",
                "clinic": f"Clinic {number}", "clinic_address": "Clinic Street",
                "chamber_district": self.district.pk, "chamber_city": self.city.pk,
                "chamber_name": f"Chamber {number}", "chamber_address": f"Chamber Street {number}",
                "clinic_phone": "01712345670"}

    def create_profile(self, code, label, *, chamber_count=1, submit=True):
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
                        "division": self.district.division_id, "district": self.district.pk,
                        "city": self.city.pk, "postal_code": "1200"},
            "documents": {"certificate": pdf(), "registration_certificate": pdf()},
        }
        for step, data in forms.items():
            self.assertEqual(client.post(reverse("doctor-profile-step", args=[step]), {**data, "action": "next"}).status_code, 302, step)
        practice = reverse("doctor-profile-step", args=["practice"])
        for number in range(chamber_count):
            if {"basic": 1, "standard": 2}.get(code) == number + 1:
                self.assertNotContains(client.get(f"{practice}?chamber={number}"), 'value="add"')
            self.assertEqual(client.post(f"{practice}?chamber={number}", {
                **self.chamber_data(number), "action": "next",
            }).status_code, 302)
        if chamber_count == {"basic": 1, "standard": 2}.get(code):
            self.assertEqual(client.post(f"{practice}?chamber={chamber_count}", {
                **self.chamber_data(chamber_count), "action": "next",
            }).status_code, 400)
        if not submit:
            return client, None
        self.assertRedirects(
            client.post(reverse("doctor-profile-step", args=["review"]), {"consent": "on"}),
            reverse("dashboard" if code == "basic" else "doctor-checkout"), fetch_redirect_response=False,
        )
        if code == "basic":
            self.assertContains(client.get(reverse("dashboard")), "আবেদন সফলভাবে জমা হয়েছে")
        doctor = Doctor.objects.get(owner__email=email)
        self.assertEqual(client.get(doctor.get_absolute_url()).status_code, 404)
        return client, doctor

    def test_simple_doctor_registration_is_visible_to_admin_and_private_to_directory(self):
        join = reverse("doctor-join")
        client = Client()
        self.assertContains(client.get("/"), "ডাক্তার হিসেবে যোগ দিন")
        self.assertContains(client.get(join), "পাসওয়ার্ড নিশ্চিত করুন")
        self.assertEqual(list(client.get(join).context["form"].fields), [
            "full_name", "email", "phone", "password1", "password2",
        ])
        data = {
            "full_name": "New Doctor Example", "email": "newdoctor@example.invalid",
            "phone": "01712345678", "password1": "Doctor-test-password-567!",
            "password2": "Doctor-test-password-567!",
        }
        plan_url = reverse("doctor-onboarding")
        self.assertRedirects(client.post(join, data), plan_url)
        user = User.objects.get(email=data["email"])
        self.assertEqual(user.role, "doctor")
        self.assertEqual(user.get_full_name(), data["full_name"])
        self.assertEqual(user.phone, "+8801712345678")
        self.assertTrue(user.check_password(data["password1"]))
        self.assertFalse(user.email_verified)
        self.assertIn("ইমেইল ঠিকানা যাচাই করুন", mail.outbox[-1].subject)
        activation = urlsplit(mail.outbox[-1].body.split()[-1]).path
        self.assertContains(client.get(reverse("dashboard")), "আপনার প্ল্যান বেছে নিন")
        client.get("/language/en/")
        self.assertContains(client.get(reverse("dashboard")), "Choose Your Plan")
        self.assertContains(client.get(reverse("doctor-onboarding")), "Verify your email address")
        self.assertFalse(Doctor.objects.filter(owner=user).exists())
        self.assertNotContains(Client().get("/doctors/", {"q": data["full_name"]}), user.email)

        account_url = reverse("admin-doctor-account", args=[user.pk])
        admin_dashboard = self.staff.get(reverse("dashboard"))
        self.assertContains(admin_dashboard, 'id="pending-doctor-registrations"')
        self.assertContains(admin_dashboard, reverse("admin-doctors") + "?status=onboarding")
        self.assertContains(admin_dashboard, user.email)
        self.assertContains(admin_dashboard, account_url)
        self.assertContains(self.staff.get(account_url), user.phone)
        login = Client().post(reverse("doctor-login"), {"username": user.email, "password": data["password1"]})
        self.assertRedirects(login, reverse("dashboard"))
        duplicate = Client().post(join, {**data, "email": data["email"].upper()})
        self.assertTrue(duplicate.context["form"].has_error("email"))
        self.assertEqual(User.objects.filter(email__iexact=data["email"]).count(), 1)
        self.assertRedirects(client.get(activation), plan_url)
        self.assertContains(client.get(plan_url), 'name="plan"')
        self.assertFalse(Doctor.objects.filter(owner=user).exists())

    def test_doctor_registration_validation_and_portal_role(self):
        join = reverse("doctor-join")
        login_url = reverse("doctor-login")
        password = "Test-doctor-password-842!"
        data = {"full_name": "Validation Doctor", "email": "validate@example.invalid",
                "phone": "01712345678", "password1": password, "password2": password}
        for field, value in (("email", "bad-email"), ("phone", "invalid"),
                             ("password1", "12345678"), ("password2", "different-password")):
            with self.subTest(field=field):
                response = self.client.post(join, {**data, field: value})
                self.assertTrue(response.context["form"].has_error(field))
                self.assertFalse(User.objects.filter(email=data["email"]).exists())

        patient = User.objects.create_user("patient-test", "patient-test@example.invalid", password)
        for path in (join, login_url):
            page = self.client.get(path)
            self.assertNotContains(page, 'href="/accounts/login/"')
            self.assertNotContains(page, 'href="/accounts/register/patient/"')

        response = self.client.post(login_url, {"username": patient.email, "password": password})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.client.force_login(patient)
        self.assertNotContains(self.client.post(join, data), 'name="password1"')
        self.assertFalse(User.objects.filter(email=data["email"]).exists())
        patient.refresh_from_db()
        self.assertEqual(patient.role, "patient")

    def test_doctor_plan_selection_and_admin_configuration(self):
        plan_url = reverse("doctor-onboarding")
        for code in ("basic", "standard", "pro"):
            with self.subTest(plan=code):
                user = User.objects.create_user(
                    f"doctor-{code}", f"doctor-{code}@example.invalid",
                    role="doctor", email_verified=True, phone_verified=True,
                )
                client = Client()
                client.force_login(user)
                client.get("/language/en/")
                page = client.get(plan_url)
                self.assertContains(page, 'name="plan"', count=3)
                for text in ("FREE", "$1,000.00", "$1,500.00", "1 chamber", "2 chambers",
                             "Unlimited chambers", "Standard listing", "Own number",
                             "Verified badge", "Top placement", "Email alerts", "WhatsApp alerts", "SMS alerts"):
                    self.assertContains(page, text)
                self.assertEqual(client.post(plan_url, {"plan": ["basic", "pro"]}).status_code, 200)
                user.refresh_from_db()
                self.assertIsNone(user.onboarding_plan_id)
                self.assertRedirects(client.post(plan_url, {"plan": code}),
                                     reverse("doctor-profile-completion"), fetch_redirect_response=False)
                user.refresh_from_db()
                self.assertEqual(user.onboarding_plan.code, code)
                self.assertEqual(client.get(plan_url).context["selected"], user.onboarding_plan_id)
                self.assertRedirects(
                    client.get(reverse("doctor-profile-completion")),
                    reverse("doctor-profile-step", args=["personal"]),
                )
                self.assertFalse(Doctor.objects.filter(owner=user).exists())
                self.assertFalse(Subscription.objects.exists())
                self.assertFalse(WooDoctorOrder.objects.exists())

        standard = Plan.objects.get(code="standard")
        response = self.staff.post(f"/operations/plans/{standard.pk}/", {
            "code": "standard", "label": standard.label, "monthly_usd": "1125.50",
            "chamber_limit": 2, "benefits_en": "Updated English benefit",
            "benefits_bn": "হালনাগাদ বাংলা সুবিধা",
        })
        self.assertEqual(response.status_code, 302)
        page = client.get(plan_url)
        self.assertContains(page, "$1,125.50")
        self.assertContains(page, "Updated English benefit")

        response = self.staff.post(f"/operations/plans/{standard.pk}/", {
            "code": "standard", "label": "Practice Plus", "label_bn": "প্র্যাকটিস প্লাস",
            "monthly_usd": "1125.50", "monthly_bdt": "120000", "display_currency": "BDT",
            "term_months": 3, "chamber_limit": 2, "benefits_en": "Updated English benefit",
            "benefits_bn": "হালনাগাদ বাংলা সুবিধা",
        })
        self.assertEqual(response.status_code, 302)
        page = client.get(plan_url)
        for text in ("Practice Plus", "৳120,000.00", "3-month term", "$3,376.50 USD at checkout"):
            self.assertContains(page, text)
        client.get("/language/bn/")
        page = client.get(plan_url)
        self.assertContains(page, "প্র্যাকটিস প্লাস")
        self.assertContains(page, "হালনাগাদ বাংলা সুবিধা")

        Plan.objects.filter(pk=standard.pk).update(monthly_usd=None)
        page = client.get(plan_url)
        self.assertContains(page, 'name="plan"', count=3)
        self.assertEqual(client.post(plan_url, {"plan": "standard"}).status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.onboarding_plan.code, "pro")

    def test_full_application_starts_checkout_only_for_paid_plans(self):
        Plan.objects.filter(code="standard").update(term_months=3)
        for code, limit, months, total in (
            ("basic", 1, None, None), ("standard", 2, 3, "3000.00"), ("pro", 4, 1, "1500.00"),
        ):
            with self.subTest(plan=code):
                client, doctor = self.create_profile(code, f"application-{code}", chamber_count=limit)
                self.assertEqual(doctor.chambers.count(), limit)
                self.assertEqual(list(doctor.chambers.order_by("pk").values_list("address", flat=True)),
                                 [f"Chamber Street {number}" for number in range(limit)])
                self.assertEqual(doctor.chambers.filter(schedules__weekday=self.slot.weekday()).count(), limit)
                self.assertEqual(doctor.max_fee, 700 + (limit - 1) * 100)
                self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
                self.assertFalse(Subscription.objects.filter(doctor=doctor).exists())
                requests = PlanRequest.objects.filter(doctor=doctor)
                client.get("/language/en/")
                dashboard = client.get(reverse("dashboard"))
                if total is None:
                    self.assertFalse(requests.exists())
                    self.assertEqual(doctor.status, "pending")
                    self.assertContains(dashboard, "pending review by our team")
                else:
                    request = requests.get()
                    self.assertEqual(request.months, months)
                    self.assertEqual(request.quoted_usd, Decimal(total))
                    self.assertEqual(request.woo_order.status, "pending")
                    self.assertContains(dashboard, "Awaiting payment")

    def test_submission_rechecks_chamber_limit_after_plan_change(self):
        client, _ = self.create_profile("pro", "chamber-downgrade", chamber_count=2, submit=False)
        client.get("/language/en/")
        review = reverse("doctor-profile-step", args=["review"])
        self.assertContains(client.get(review), "Chamber Street 1")
        self.assertContains(client.get(review), "Top placement")
        client.post(reverse("doctor-onboarding"), {"plan": "basic"})
        blocked = client.post(review, {"consent": "on"})
        self.assertContains(blocked, "Keep the number of chambers within your selected plan limit.")
        self.assertFalse(Doctor.objects.filter(owner__email="chamber-downgrade@example.invalid").exists())
        practice = reverse("doctor-profile-step", args=["practice"])
        self.assertRedirects(client.post(f"{practice}?chamber=0", {"action": "remove"}),
                             f"{practice}?chamber=0")
        self.assertEqual(client.get(f"{practice}?chamber=0").context["form"]["languages"].value(), "Bangla")
        self.assertRedirects(client.post(review, {"consent": "on"}), reverse("dashboard"), fetch_redirect_response=False)
        self.assertRedirects(client.post(review, {"consent": "on"}), reverse("dashboard"), fetch_redirect_response=False)
        doctor = Doctor.objects.get(owner__email="chamber-downgrade@example.invalid")
        self.assertEqual(doctor.chambers.get().name, "Chamber 1")

    def test_application_rejects_incomplete_fields_and_invalid_uploads(self):
        user = User.objects.create_user("invalid-profile", "invalid-profile@example.invalid", role="doctor",
                                        email_verified=True, phone_verified=True, phone="+8801712345678",
                                        onboarding_plan=Plan.objects.get(code="basic"))
        self.client.force_login(user)
        practice = reverse("doctor-profile-step", args=["practice"])
        data = self.chamber_data()
        for key, value, error in (
            ("chamber_name", "", "chamber_name"), ("clinic_phone", "invalid", "clinic_phone"),
            ("closes", data["opens"], "closes"), ("chamber_city", "", "chamber_city"),
        ):
            with self.subTest(field=key):
                response = self.client.post(practice, {**data, key: value, "action": "next"})
                self.assertTrue(response.context["form"].has_error(error))
        address = reverse("doctor-profile-step", args=["address"])
        other = Division.objects.create(name="Other division", slug="invalid-division")
        response = self.client.post(address, {
            "present_address": "A", "permanent_address": "B", "division": other.pk,
            "district": self.district.pk, "city": self.city.pk, "postal_code": "1200", "action": "next",
        })
        self.assertTrue(response.context["form"].has_error("district"))
        documents = reverse("doctor-profile-step", args=["documents"])
        response = self.client.post(documents, {
            "certificate": SimpleUploadedFile("fake.pdf", b"%PDF-not-a-document\n%%EOF"),
            "action": "save",
        })
        self.assertTrue(response.context["form"].has_error("certificate"))
        self.assertRedirects(self.client.post(documents, {
            "certificate": SimpleUploadedFile("certificate.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"),
            "action": "save",
        }), documents)
        draft = DoctorProfileCompletion.objects.get(owner=user)
        upload = reverse("doctor-profile-upload", args=[draft.pk, "certificate"])
        attachment = self.client.get(upload)
        self.assertEqual(attachment.status_code, 200)
        self.assertTrue(attachment.headers["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(attachment.headers["X-Content-Type-Options"], "nosniff")
        attachment.close()
        another = Client()
        another.force_login(User.objects.create_user("upload-other", "upload-other@example.invalid"))
        self.assertEqual(another.get(upload).status_code, 403)
        verify = self.client.post(reverse("doctor-profile-step", args=["review"]), {"consent": "on"})
        self.assertIn("documents", verify.context["incomplete"])
        self.assertFalse(Doctor.objects.filter(owner=user).exists())

    def test_save_and_resume_private_doctor_draft(self):
        user = User.objects.create_user(
            "draft-doctor", "draft@example.invalid", role="doctor", email_verified=True,
            phone_verified=True, phone="+8801712345678", onboarding_plan=Plan.objects.get(code="basic"),
        )
        self.client.force_login(user)
        step = reverse("doctor-profile-step", args=["personal"])
        self.assertRedirects(
            self.client.post(step, {"name": "Saved Name", "action": "save", "email": "wrong@example.invalid"}),
            step,
        )
        self.assertEqual(self.client.get(step).context["form"]["name"].value(), "Saved Name")
        self.assertEqual(self.client.get(step).context["form"]["email"].value(), user.email)
        other_session = Client()
        other_session.force_login(user)
        self.assertRedirects(other_session.get(reverse("doctor-profile-completion")), step)
        review = other_session.post(reverse("doctor-profile-step", args=["review"]), {"consent": "on"})
        self.assertIn("personal", review.context["incomplete"])
        self.assertFalse(Doctor.objects.filter(owner=user).exists())
        draft = DoctorProfileCompletion.objects.get(owner=user)
        draft.details.update(
            address={"district": str(self.district.pk), "city": str(self.city.pk)},
            practice={"clinic": "Legacy clinic", "clinic_address": "Legacy street", "languages": "Bangla"},
        )
        draft.save(update_fields=["details"])
        practice = other_session.get(reverse("doctor-profile-step", args=["practice"])).context["form"]
        self.assertEqual(practice["chamber_name"].value(), "Legacy clinic")
        self.assertEqual(practice["chamber_address"].value(), "Legacy street")
        self.assertEqual(practice["chamber_city"].value(), str(self.city.pk))
        address = other_session.get(reverse("doctor-profile-step", args=["address"])).context["form"]
        self.assertEqual(address["division"].value(), self.district.division_id)

    def pay(self, client, path, order_id, amount, currency, fail_first=False, mismatch_product=False):
        order = {"id": order_id, "status": "pending", "total": amount, "currency": currency,
                 "payment_url": f"https://store.example.invalid/order-pay/{order_id}"}
        if path == reverse("doctor-checkout"):
            owner_id = client.session.get("_auth_user_id")
            record = PlanRequest.objects.get(doctor__owner_id=owner_id, status="pending")
            order.update(
                meta_data=[{"key": "best_doctors_request", "value": str(record.pk)}],
                line_items=[{"product_id": int({"standard": "4", "pro": "5"}[record.plan.code]),
                             "quantity": 1, "total": amount}],
            )
        elif path.startswith("/appointments/"):
            appointment_id = int(path.rstrip("/").split("/")[-2]) if path.rstrip("/").endswith("/payment") else int(path.rstrip("/").split("/")[-1])
            order.update(
                meta_data=[{"key": "best_doctors_appointment", "value": str(appointment_id)}],
                line_items=[{"product_id": 6, "quantity": 1, "total": amount}],
            )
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
            self.assertEqual(WooDoctorOrder.objects.get(order_id=order_id).status, "failed")
            self.assertTrue(WooDoctorPaymentEvent.objects.filter(order__order_id=order_id, status="failed").exists())
            with patch("billing.woocommerce.request_order") as api:
                self.assertEqual(client.post(path)["Location"], order["payment_url"])
                api.assert_not_called()
        remote = {**order, "status": "processing", "transaction_id": f"workflow-{order_id}",
                  "payment_method": "stripe", "date_paid_gmt": timezone.now().isoformat()}
        if mismatch_product:
            remote["line_items"] = [{**remote["line_items"][0], "product_id": 999}]
        if fail_first:
            with patch("billing.woocommerce.request_order", return_value={**remote, "currency": "BDT"}):
                self.assertRedirects(client.post(path, {"action": "check-status"}), path, fetch_redirect_response=False)
            self.assertEqual(WooDoctorOrder.objects.get(order_id=order_id).status, "failed")
            if order_id == 101:
                with patch("billing.woocommerce.request_order", return_value=remote) as api:
                    self.assertRedirects(client.post(path, {"action": "check-status"}), path, fetch_redirect_response=False)
                    api.assert_called_once_with(order_id=order_id)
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
            self.assertEqual(doctor_client.get(document)["Cache-Control"], "private, no-store")
            approval = reverse("admin-doctor-moderate", args=[doctor.pk, "approve"])
            submission = Notification.objects.filter(user=self.admin, event_key=f"doctor-profile:{doctor.pk}")
            if price:
                self.assertEqual(self.staff.get(document).status_code, 200)
                self.assertEqual(self.staff.get(reverse("doctor-profile-review", args=[doctor.pk])).status_code, 404)
                self.assertFalse(submission.exists())
                self.assertEqual(self.staff.post(approval).status_code, 404)
                self.pay(doctor_client, reverse("doctor-checkout"), number, price, "USD", fail_first=True)
                paid = WooDoctorOrder.objects.get(order_id=number)
                self.assertEqual((str(paid.amount), paid.currency, paid.status, paid.transaction_id),
                                 (price, "USD", "settled", f"workflow-{number}"))
                self.assertEqual(list(paid.history.values_list("status", flat=True)), ["failed", "processing"])
                doctor.refresh_from_db()
                self.assertEqual(doctor.status, "pending")
                self.assertFalse(Subscription.active().filter(doctor=doctor).exists())
                self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
            else:
                self.assertFalse(PlanRequest.objects.filter(doctor=doctor).exists())
            self.assertEqual(submission.count(), 1)
            self.assertEqual(self.staff.get(document).status_code, 200)
            self.assertEqual(self.staff.post(approval).status_code, 302)
            self.assertTrue(Doctor.public().filter(pk=doctor.pk).exists())
            public_profile = Client().get(doctor.get_absolute_url())
            self.assertContains(public_profile, "+8801712345670")
            for private_value in (doctor.owner.email, doctor.owner.phone, "Private address", document):
                self.assertNotContains(public_profile, private_value)
            self.assertTrue(Subscription.active().filter(doctor=doctor, plan__code=code).exists())
            self.assertTrue(Notification.objects.filter(user=doctor.owner, event="profile_approved").exists())

        _, rejected = self.create_profile("basic", "rejected")
        self.staff.post(reverse("admin-doctor-moderate", args=[rejected.pk, "reject"]), {"reason": "Registration document is unreadable."})
        rejected.refresh_from_db()
        self.assertEqual(rejected.review_note, "Registration document is unreadable.")
        self.assertTrue(Notification.objects.filter(user=rejected.owner, event="profile_rejected").exists())
        self.assertFalse(Doctor.public().filter(pk=rejected.pk).exists())
        corrections_client, corrections = self.create_profile("basic", "corrections")
        corrections_url = reverse("admin-doctor-moderate", args=[corrections.pk, "request-corrections"])
        self.assertEqual(self.staff.post(corrections_url, {"reason": "Upload a clearer BMDC certificate."}).status_code, 302)
        corrections.refresh_from_db()
        self.assertEqual((corrections.status, corrections.review_note_type, corrections.review_note),
                         ("pending", "correction", "Upload a clearer BMDC certificate."))
        self.assertFalse(Doctor.public().filter(pk=corrections.pk).exists())
        self.assertContains(self.staff.get(reverse("admin-doctor-detail", args=[corrections.pk])), "Requested corrections")
        self.assertEqual(corrections_client.post(corrections_url, {"reason": "self approve"}).status_code, 403)
        self.assertEqual(Client().get(corrections.get_absolute_url()).status_code, 404)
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
                "age": "42", "gender": "Female",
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
        self.assertTrue(Notification.objects.filter(user=patient, event="payment_success", event_key__startswith="appointment:").exists())
        doctor_client.post(f"/appointments/{appointment.pk}/cancelled/")
        self.assertTrue(Notification.objects.filter(user=patient, event="appointment_cancelled").exists())
        self.assertTrue(Notification.objects.filter(user=self.admin, event="doctor_cancelled").exists())
        self.assertEqual(patient_client.get(reverse("notification-admin")).status_code, 403)
        patient_client.get("/language/en/")
        self.assertContains(patient_client.get(reverse("notification-inbox")), "Notifications")
        self.staff.post(reverse("admin-doctor-moderate", args=[doctor.pk, "suspend"]))
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
        self.staff.post(reverse("admin-delete-doctor", args=[doctor.pk]))
        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
        self.assertTrue(Notification.objects.filter(user=self.admin, event="account_activity").exists())


    def test_woo_payment_with_wrong_plan_product_is_not_settled(self):
        doctor_client, doctor = self.create_profile("standard", "wrong-product")
        self.pay(doctor_client, reverse("doctor-checkout"), 301, "1000.00", "USD", mismatch_product=True)
        order = WooDoctorOrder.objects.get(order_id=301)
        self.assertEqual(order.status, "pending")
        self.assertFalse(Subscription.active().filter(doctor=doctor).exists())
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())
        self.assertTrue(order.history.filter(status="processing", transaction_id="workflow-301").exists())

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
        self.assertNotContains(self.staff.get(reverse("notification-admin"), {"state": "failed", "channel": "whatsapp"}), "Plain text notice")
        self.assertContains(self.staff.get(reverse("notification-admin"), {"state": "failed", "channel": "sms"}), "Plain text notice")
        settings_url = reverse("notification-admin-preferences", args=[patient.pk])
        self.assertEqual(inbox.get(settings_url).status_code, 403)
        self.assertEqual(self.staff.post(settings_url, {"language": "en", "email": "on"}).status_code, 302)
        patient.notificationpreference.refresh_from_db()
        self.assertTrue(patient.notificationpreference.email)
        self.assertFalse(patient.notificationpreference.whatsapp)

    def test_rejected_doctor_email_and_expiry_notice(self):
        from care.notifications import notify

        owner = User.objects.create_user("expiry-doctor", "expiry@example.invalid", role="doctor", email_verified=True)
        doctor = Doctor.objects.create(owner=owner, name="Expiry Doctor", slug="expiry-doctor", specialty=self.specialty)
        now = timezone.now()
        term = Subscription.objects.create(
            doctor=doctor, plan=Plan.objects.get(code="basic"),
            starts=now - timedelta(days=31), expires=now - timedelta(hours=1),
        )
        self.staff.post(reverse("admin-doctor-moderate", args=[doctor.pk, "reject"]), {"reason": "Please correct your registration number."})
        owner.refresh_from_db()
        self.assertFalse(owner.is_active)
        for _ in range(2):
            call_command("notify_patients", stdout=StringIO())
        self.assertEqual(Notification.objects.filter(user=owner, event_key=f"doctor-expired:{term.pk}").count(), 1)
        self.assertEqual(NotificationDelivery.objects.get(
            notification__user=owner, notification__event="profile_rejected", channel="email",
        ).status, "sent")
        self.assertTrue(any(message.to == [owner.email] for message in mail.outbox))
