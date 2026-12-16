import re
from datetime import timedelta

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from accounts.models import User
from care.models import Appointment, Review
from directory.models import (
    Chamber,
    District,
    Division,
    Doctor,
    Hospital,
    Schedule,
    Specialty,
    Upazila,
)
from directory.forms import ApplicationForm
from publishing.models import Article, NavigationLink


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PlatformTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.patient = User.objects.create_user(
            "patient", "patient@example.invalid", "Long-patient-pass-293"
        )
        cls.owner = User.objects.create_user(
            "doctor", "doctor@example.invalid", "Long-doctor-pass-293"
        )
        cls.staff = User.objects.create_superuser(
            "admin", "admin@example.invalid", "Long-staff-pass-293"
        )
        cls.div = Division.objects.create(name="Dhaka", slug="dhaka")
        cls.dist = District.objects.create(name="Dhaka", slug="dhaka", division=cls.div)
        cls.loc = Upazila.objects.create(
            name="Mirpur", slug="mirpur", district=cls.dist
        )
        cls.spec = Specialty.objects.create(
            name="Medicine", name_bn="মেডিসিন", slug="medicine"
        )
        cls.hospital = Hospital.objects.create(
            name="Test hospital", slug="hospital", location=cls.loc
        )
        cls.doctor = Doctor.objects.create(
            name="Test doctor",
            name_bn="পরীক্ষা",
            slug="পরীক্ষা",
            specialty=cls.spec,
            location=cls.loc,
            owner=cls.owner,
            status="approved",
            min_fee=100,
            consultation_types=["In-Clinic Visit"],
            hospital=cls.hospital,
        )
        cls.chamber = Chamber.objects.create(
            name="Test chamber", doctor=cls.doctor, address="Test", fee=100
        )
        cls.start = (timezone.localtime() + timedelta(days=2)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        Schedule.objects.create(
            chamber=cls.chamber,
            weekday=cls.start.weekday(),
            opens="09:00",
            closes="12:00",
        )
        cls.pending = Doctor.objects.create(
            name="Hidden listing", slug="hidden", specialty=cls.spec
        )

    def activate_plan(self):
        from billing.models import PatientPlan
        from billing.patients import submit_receipt, reconcile_patient
        plan = PatientPlan.objects.create(label="Test membership", price_bdt=250, days=30, instructions="Test only")
        receipt = submit_receipt(self.patient, plan, "Bank", "TEST-RECEIPT")
        reconcile_patient(receipt.pk, self.staff, "settled", 250)
        return receipt

    def completed_visit(self):
        return Appointment.objects.create(patient=self.patient, chamber=self.chamber, start=self.start-timedelta(days=7), status="completed", name="Patient", phone="01700000000", visit="New patient", consultation="In-Clinic Visit")

    def settle_appointment(self, booking):
        from care.payments import record_appointment_order

        payment = booking.payment
        payment.order_id = booking.pk
        payment.product_id = 77
        payment.save(update_fields=["order_id", "product_id"])
        with override_settings(WOO_PAYMENT_METHODS={"stripe"}):
            record_appointment_order(payment.order_id, {
                "id": payment.order_id, "status": "processing", "total": str(payment.amount),
                "currency": payment.currency, "payment_method": "stripe",
                "transaction_id": f"settled-{booking.pk}", "date_paid_gmt": timezone.now().isoformat(),
                "meta_data": [{"key": "best_doctors_appointment", "value": str(booking.pk)}],
                "line_items": [{"product_id": 77, "quantity": 1, "total": str(payment.amount)}],
            })

    def test_public_routes(self):
        for path in [
            "/",
            "/doctors/",
            self.doctor.get_absolute_url(),
            "/doctor-registration/",
            "/specialties/",
            "/specialties/medicine/",
            "/hospitals/",
            "/hospitals/hospital/",
            "/blog/",
            "/services/",
            "/faq/",
            "/contact/",
            "/accounts/login/",
            "/accounts/signup/",
            "/sitemap.xml",
            "/robots.txt",
        ]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/doctor/hidden/").status_code, 404)

    def test_localized_error_pages(self):
        from django.test import RequestFactory
        from django.template.loader import render_to_string
        from config.urls import handler500

        for lang in ("en", "bn"):
            request = RequestFactory().get("/")
            request.COOKIES["bd_lang"] = lang
            with self.assertNumQueries(0):
                response = handler500(request)
                self.assertContains(response, f'lang="{lang}"', status_code=500)
            for code in (400, 403, 404):
                self.assertIn(f'lang="{lang}"', render_to_string(f"{code}.html", {"lang": lang}))

    def test_public_header_footer_language_and_patient_access(self):
        for placement in ("header", "footer"):
            NavigationLink.objects.create(
                label="Patient Registration",
                path="/accounts/register/patient/",
                placement=placement,
            )
            NavigationLink.objects.create(
                label="Patient Login",
                path="/accounts/login/",
                placement=placement,
            )
            for label, path in (
                ("Doctor Registration", "/doctor-registration/?source=menu"),
                ("Join as a Doctor", "/accounts/join/doctor"),
                ("Doctor Signup", "/accounts/register/doctor/"),
            ):
                NavigationLink.objects.create(label=label, path=path, placement=placement)

        public_links = {
            "/", "/doctors/", "/hospitals/", "/specialties/", "/services/",
            "/blog/", "/contact/", "/diseases/", "/plans/", "/faq/",
            "/accounts/join/doctor/", "/about/", "/developers/", "#top", "/accounts/login/admin/",
            "/language/bn/?next=/", "/language/en/?next=/",
            "https://github.com/sadid-ad", "https://github.com/ratuuulhasan",
        }
        for lang, join_label in (("en", "Join as a Doctor"), ("bn", "ডাক্তার হিসেবে যোগ দিন")):
            self.assertRedirects(self.client.get(f"/language/{lang}/?next=/"), "/")
            response = self.client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, f'<html lang="{lang}">', html=False)
            header, footer = re.findall(r"<header>.*?</header>|<footer>.*?</footer>", response.content.decode(), re.S)
            self.assertRegex(header, rf'(?s)class="btn btn-primary btn-sm doctor-cta">\s*<svg .*?</svg>\s*<span>{join_label}</span>\s*</a>')
            links = re.findall(r'<a href="([^"]+)"', header + footer)
            self.assertEqual(set(links), public_links)
            self.assertEqual(links.count("/accounts/join/doctor/"), 2)
            self.assertEqual(footer.count('href="/accounts/login/admin/"'), 1)
            self.assertIn("অ্যাডমিন লগইন" if lang == "bn" else "Admin Login", footer)
            self.assertNotIn("newsletter", footer.lower())
            self.assertNotContains(response, "/accounts/register/patient/")
            self.assertNotContains(response, "Patient Login")
            self.assertNotContains(response, "Patient Registration")
            for path in sorted(public_links):
                with self.subTest(lang=lang, path=path):
                    if path == "#top":
                        self.assertContains(response, 'id="top"')
                    elif path.startswith("https://"):
                        self.assertIn(f'href="{path}"', footer)
                    elif path.startswith("/language/"):
                        self.assertRedirects(self.client.get(path), "/")
                        self.assertRedirects(self.client.get(f"/language/{lang}/?next=/"), "/")
                    else:
                        page = self.client.get(path, follow=True)
                        self.assertContains(page, f'<html lang="{lang}">')

        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        self.assertEqual(self.client.get("/accounts/register/patient/").status_code, 200)
        self.assertEqual(self.client.get("/diseases/").status_code, 200)
        self.assertEqual(self.client.get(self.doctor.get_absolute_url()).status_code, 200)

        self.client.force_login(self.staff)
        for lang in ("en", "bn"):
            self.client.get(f"/language/{lang}/?next=/")
            response = self.client.get("/")
            self.assertContains(response, 'href="/notifications/"')
            self.assertContains(response, 'href="/dashboard/"', count=1)
            for path in ("/notifications/", "/dashboard/"):
                with self.subTest(lang=lang, path=path):
                    self.assertEqual(self.client.get(path, follow=True).status_code, 200)

    def test_hospital_directory_features_photos_and_paginates(self):
        Hospital.objects.create(
            name="BIRDEM General Hospital", slug="birdem-general-hospital", verified=True,
        )
        self.hospital.cover = "hospitals/directory-test.jpg"
        self.hospital.verified = True
        self.hospital.save(update_fields=["cover", "verified"])
        Hospital.objects.bulk_create([
            Hospital(name=f"Directory hospital {number}", slug=f"directory-hospital-{number}")
            for number in range(11)
        ])
        for lang, heading in (("en", "Featured Hospitals"), ("bn", "নির্বাচিত হাসপাতাল")):
            with self.subTest(lang=lang):
                self.client.get(f"/language/{lang}/?next=/hospitals/")
                featured = self.client.get("/hospitals/")
                self.assertContains(featured, heading)
                self.assertContains(featured, 'name="hospital-filters"', count=5)
                self.assertNotContains(featured, 'name="name"')
                self.assertContains(featured, 'class="hospital-card"', count=3)
                self.assertContains(featured, 'href="?tab=all"')
                self.assertContains(featured, "birdem-general-hospital.webp")
                self.assertContains(featured, "/media/hospitals/directory-test.jpg")
                first = self.client.get("/hospitals/", {"all": 1})
                second = self.client.get("/hospitals/", {"all": 1, "page": 2})
                self.assertContains(first, 'class="hospital-card"', count=12)
                self.assertContains(first, "?tab=all&amp;page=2")
                self.assertContains(second, 'class="hospital-card"', count=1)
                self.assertFalse(set(first.context["page"]).intersection(second.context["page"]))
                self.assertEqual(self.client.get("/hospitals/hospital/").status_code, 200)

    def test_hospital_directory_tab_fallbacks(self):
        from unittest.mock import patch

        with patch("directory.views.featured_hospitals", return_value=Hospital.objects.none()):
            response = self.client.get("/hospitals/?tab=featured")
            self.assertFalse(response.context["show_featured"])
            self.assertNotContains(response, 'class="hospital-tabs"')
            self.assertIn(self.hospital, response.context["page"])
        with patch("directory.views.Hospital.objects.select_related", return_value=Hospital.objects.none()):
            response = self.client.get("/hospitals/")
            self.assertNotContains(response, 'class="hospital-tabs"')
            self.assertContains(response, 'class="directory-empty"', count=1)

    def test_hospital_directory_tab_filters(self):
        response = self.client.get("/hospitals/?q=Test")
        self.assertFalse(response.context["show_featured"])
        self.assertEqual(response.context["match_count"], 1)
        partial = self.client.get("/hospitals/?q=Test&tab=featured", HTTP_X_HOSPITAL_RESULTS="1")
        self.assertTrue(partial.context["show_featured"])
        self.assertContains(partial, 'class="hospital-card"', count=1)
        self.assertNotContains(partial, 'id="hospital-search"')
        self.assertContains(partial, "?q=Test&amp;tab=all")
        for field, value in {"division": self.div.pk, "district": self.dist.pk,
                             "location": self.loc.pk, "name": self.hospital.name}.items():
            self.assertEqual(list(self.client.get("/hospitals/", {field: value}).context["page"]), [self.hospital])

    def test_hospital_directory_combines_search_and_filters(self):
        hospital = self.hospital
        hospital.name_bn = "পরীক্ষা হাসপাতাল"
        hospital.kind = "Private Hospital"
        hospital.address = "Test Street"
        hospital.save(update_fields=["name_bn", "kind", "address"])
        hospital.departments.add(self.spec)
        filters = {
            "division": self.div.pk, "district": self.dist.pk, "location": self.loc.pk,
            "kind": hospital.kind, "specialty": self.spec.pk,
        }
        for field, value in filters.items():
            with self.subTest(single=field):
                self.assertEqual(list(self.client.get("/hospitals/", {field: value}).context["page"]), [hospital])
        for lang, name, type_label in (
            ("en", hospital.name, "Private Hospital"), ("bn", hospital.name_bn, "বেসরকারি হাসপাতাল"),
        ):
            with self.subTest(lang=lang):
                self.client.get(f"/language/{lang}/?next=/hospitals/")
                query = {**filters, "name": name, "q": "Test Street"}
                results = self.client.get("/hospitals/", query)
                self.assertContains(results, f'<html lang="{lang}">')
                self.assertContains(results, name)
                self.assertContains(results, type_label)
                self.assertContains(results, hospital.address)
                self.assertContains(results, 'href="/hospitals/">')
                self.assertEqual(list(results.context["page"]), [hospital])
                self.assertEqual(list(self.client.get("/hospitals/", {"q": name}).context["page"]), [hospital])
                for field in query:
                    with self.subTest(field=field):
                        self.assertFalse(self.client.get("/hospitals/", {**query, field: "missing"}).context["page"])

    def test_homepage_landing_search_in_both_languages(self):
        for lang, term, name in (
            ("en", self.doctor.name, self.doctor.name),
            ("bn", self.doctor.name_bn, self.doctor.name_bn),
        ):
            with self.subTest(lang=lang):
                self.assertRedirects(self.client.get(f"/language/{lang}/?next=/"), "/")
                landing = self.client.get("/")
                self.assertContains(landing, 'action="/#results"')
                self.assertContains(landing, 'name="q"', count=1)
                self.assertContains(landing, 'class="doctor-card"')
                self.assertContains(self.client.get("/", {"q": " "}), 'class="home-hero-photo"')
                for path in ("/doctors/", "/specialties/", "/hospitals/"):
                    self.assertContains(landing, f'href="{path}"')
                results = self.client.get("/", {"q": term})
                self.assertContains(results, f'<html lang="{lang}">')
                self.assertContains(results, 'id="results"')
                self.assertContains(results, name)
                self.assertContains(results, f'href="{self.doctor.get_absolute_url()}"')
                self.assertNotContains(results, 'name="min_fee"')
                self.assertContains(self.client.get("/", {"q": "chest pain"}), 'role="alert"')
                self.assertContains(self.client.get("/doctors/"), 'name="min_fee"')

    def test_search_and_filters(self):
        for q in ["পরীক্ষা", "Medicine", "মেডিসিন", "Mirpur", "Test hospital"]:
            r = self.client.get(
                "/", {"q": q, "specialty": self.spec.pk, "min_fee": 80, "max_fee": 150}
            )
            self.assertEqual(r.context["page"].paginator.count, 1)
        for params in [
            {"max_fee": 10},
            {"district": "bad"},
            {"division": self.div.pk + 10},
        ]:
            self.assertEqual(
                self.client.get("/", params).context["page"].paginator.count, 0
            )

    def test_doctor_directory_search_and_combined_filters(self):
        from unittest.mock import patch
        from directory.models import Department

        department = Department.objects.create(name="Test department", slug="test-department")
        self.spec.department = department
        self.spec.save(update_fields=["department"])
        filters = {
            "district": self.dist.pk,
            "hospital": self.hospital.pk,
            "specialty": self.spec.pk,
            "department": department.pk,
            "availability": "open",
        }
        for lang, name, term in (
            ("en", self.doctor.name, self.hospital.name),
            ("bn", self.doctor.name_bn, self.spec.name_bn),
        ):
            with self.subTest(lang=lang), patch("directory.search.timezone.localtime", return_value=self.start):
                self.client.get(f"/language/{lang}/?next=/doctors/")
                search = {**filters, "q": term, "name": name}
                page = self.client.get("/doctors/", search)
                self.assertContains(page, f'<html lang="{lang}">')
                self.assertContains(page, 'href="/doctors/">')
                self.assertEqual([d.pk for d in page.context["page"]], [self.doctor.pk])
                for field in ("district", "hospital", "specialty", "department", "name", "q"):
                    with self.subTest(field=field):
                        empty = self.client.get("/doctors/", {**search, field: "999999999"})
                        self.assertFalse(empty.context["page"])
        with patch("directory.search.timezone.localtime", return_value=self.start.replace(hour=14)):
            self.assertFalse(self.client.get("/doctors/", filters).context["page"])
        self.assertTrue(self.client.get("/doctors/").context["page"])

    def test_doctor_directory_promotes_only_eligible_public_listings(self):
        from billing.models import Payment, Plan, Subscription

        self.doctor.featured = True
        self.doctor.save(update_fields=["featured"])
        pro = Plan.objects.get(code="pro")
        now = timezone.now()
        sponsored = Doctor.objects.create(
            name="Sponsored public doctor", slug="sponsored-public", specialty=self.spec,
            status="approved", featured=True,
        )
        awaiting_payment = Doctor.objects.create(
            name="Unsettled advertisement", slug="unsettled", specialty=self.spec, status="approved",
        )
        for doctor, payment_status in (
            (sponsored, "settled"), (self.pending, "settled"), (awaiting_payment, "pending"),
        ):
            subscription = Subscription.objects.create(
                doctor=doctor, plan=pro, starts=now - timedelta(days=1), expires=now + timedelta(days=1),
            )
            Payment.objects.create(subscription=subscription, reference=doctor.slug, amount=100, status=payment_status)

        for lang, headings in (
            ("en", ("Sponsored Doctors", "Suggested Doctors")),
            ("bn", ("বিজ্ঞাপনে থাকা ডাক্তার", "প্রস্তাবিত ডাক্তার")),
        ):
            self.client.get(f"/language/{lang}/?next=/doctors/")
            response = self.client.get("/doctors/")
            for heading in headings:
                self.assertContains(response, heading)
            self.assertEqual(response.context["sponsored_doctors"], [sponsored])
            self.assertEqual(response.context["suggested_doctors"], [self.doctor])
            self.assertEqual(list(response.context["page"]), [awaiting_payment])
            self.assertNotContains(response, self.pending.get_absolute_url())

        results = self.client.get("/doctors/", {"name": sponsored.name})
        self.assertEqual(list(results.context["page"]), [sponsored])
        self.assertFalse(results.context["sponsored_doctors"])
        home = self.client.get("/")
        self.assertEqual(home.context["home_doctors"][0], sponsored)
        self.assertContains(home, sponsored.get_absolute_url())
        self.assertNotContains(home, self.pending.get_absolute_url())

    def test_bilingual_directory_search_and_admin_mapping(self):
        from directory.models import Disease

        for slug, terms in (
            ("neurology", ("Headache", "মাথাব্যথা")),
            ("general-medicine", ("Fever", "জ্বর", "Medicine Specialist")),
            ("cardiology", ("Heart Problem", "হার্টের সমস্যা")),
            ("dermatology", ("Skin Problem", "ত্বকের সমস্যা")),
        ):
            specialty = Specialty.objects.get(slug=slug)
            clinician = Doctor.objects.create(
                name=f"Mapped {slug}", slug=f"mapped-{slug}", specialty=specialty, status="approved",
            )
            for term in terms:
                for path in ("/doctors/", "/diseases/"):
                    with self.subTest(term=term, path=path):
                        page = self.client.get(path, {"q": term}).context["page"]
                        self.assertIn(clinician.pk, {doctor.pk for doctor in page})

        Chamber.objects.filter(pk=self.chamber.pk).update(clinic_name="River Clinic")
        self.doctor.department = Specialty.objects.get(slug="neurology").department
        self.doctor.save(update_fields=["department"])
        for term in ("Test doctor", "পরীক্ষা", "Medicine", "মেডিসিন", "Neurosciences", "স্নায়ুরোগ বিভাগ",
                     "Test hospital", "River Clinic", "Mirpur", "Dhaka"):
            page = self.client.get("/doctors/", {"q": term}).context["page"]
            self.assertIn(self.doctor.pk, {doctor.pk for doctor in page})

        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/dashboard/"), "/operations/diseases/")
        disease = Disease.objects.get(slug="heart-problems")
        self.assertEqual(self.client.post(f"/operations/diseases/{disease.pk}/", {
            "name": disease.name, "name_bn": disease.name_bn, "slug": disease.slug,
            "synonyms": disease.synonyms, "specialties": [self.spec.pk],
        }).status_code, 302)
        self.client.logout()
        mapped = self.client.get("/diseases/", {"q": "Heart Problem"}).context["page"]
        ids = {doctor.pk for doctor in mapped}
        self.assertIn(self.doctor.pk, ids)
        self.assertNotIn(Doctor.objects.get(slug="mapped-cardiology").pk, ids)

    def test_schedules(self):
        self.assertTrue(self.chamber.available(self.start))
        self.assertFalse(self.chamber.available(self.start.replace(hour=12)))
        Schedule.objects.create(
            chamber=self.chamber,
            weekday=self.start.weekday(),
            opens="22:00",
            closes="02:00",
        )
        self.assertTrue(
            self.chamber.available((self.start + timedelta(days=1)).replace(hour=1))
        )

    def payment_booking_data(self):
        return {"chamber": self.chamber.pk, "start": self.start.isoformat(), "name": "Test visitor",
                "phone": "01712345678", "email": self.patient.email, "age": 32, "gender": "Male",
                "consultation": "In-Clinic Visit", "visit": "New patient", "payment_method": "chamber"}

    def test_chamber_collection_and_receipt(self):
        from unittest.mock import patch
        from care.models import Notification
        self.client.force_login(self.patient)
        self.client.get("/language/en/")
        path = self.doctor.get_absolute_url() + "book/"
        data = self.payment_booking_data()
        review = self.client.post(path, {**data, "action": "review"})
        self.assertContains(review, "Pay at Chamber")
        self.assertContains(review, "Pay Online")
        data.update(action="pay", quote=review.context["quote"])
        with patch("care.payments.woocommerce.request_order") as gateway:
            checkout = self.client.post(path, data)["Location"]
            self.client.post(path, data)
            self.assertContains(self.client.post(checkout), "Please pay your consultation fee at the chamber")
            gateway.assert_not_called()
        booking = Appointment.objects.get()
        p = booking.payment
        self.assertEqual((booking.status, p.payment_method, p.status, p.hold_until), ("confirmed", "chamber", "unpaid", None))
        collect = f"/operations/patient-payments/{p.pk}/collect/"
        self.assertEqual(self.client.post(collect).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(collect).status_code, 405)
        self.assertEqual(self.client.get(checkout).status_code, 404)
        self.assertEqual(self.client.post(f"/operations/patient-payments/{p.pk}/accept/").status_code, 403)
        self.assertTrue(Notification.objects.filter(admin_booking=booking, user=self.staff, read_at=None).exists())
        self.assertContains(self.client.get("/notifications/"), "01712345678")
        self.assertContains(self.client.get("/operations/notifications/"), f"/operations/appointments/{booking.pk}/")
        self.assertContains(self.client.get(f"/operations/appointments/{booking.pk}/"), "Mark as Paid")
        filters = {"payment_method":"chamber", "doctor_id":self.doctor.pk, "payment_status":"unpaid",
                   "appointment_date":self.start.date().isoformat()}
        self.assertEqual(self.client.get("/operations/appointments/", filters).context["page"].paginator.count, 1)
        self.assertEqual(self.client.get("/operations/appointments/", {"payment_method":"online"}).context["page"].paginator.count, 0)
        totals = self.client.get("/dashboard/", filters).context["appointment_totals"]
        self.assertEqual((totals["revenue"], totals["pending"]), (0, 1))
        self.assertEqual(self.client.post(collect).status_code, 302)
        p.refresh_from_db()
        paid = p.paid_at
        self.client.post(collect)
        p.refresh_from_db()
        self.assertEqual((p.status, p.collected_by, p.paid_at, p.history.count()), ("settled", self.staff, paid, 1))
        totals = self.client.get("/dashboard/").context["appointment_totals"]
        self.assertEqual((totals["revenue"], totals["collected"], totals["pending"]), (100, 1, 0))
        self.assertContains(self.client.get("/operations/payments/patients/"), "Paid")
        updates = f"/appointments/payment-status/?id={booking.pk}"
        self.assertEqual(self.client.get(updates).json(), {})
        self.client.force_login(self.patient)
        self.assertIn("Payment receipt", self.client.get(updates).json()[str(booking.pk)])
        self.assertContains(self.client.get("/dashboard/"), "Payment receipt")
        self.assertContains(self.client.get(checkout), "Payment receipt")

    def test_chamber_api_and_cancellation(self):
        from care.services import update_booking
        self.activate_plan()
        self.client.force_login(self.patient)
        path = "/api/v1/appointments/"
        data = self.payment_booking_data()
        self.assertEqual(self.client.post(path, {**data, "payment_method":"invalid"}).status_code, 400)
        result = self.client.post(path, {**data, "payment_status":"settled"})
        self.assertEqual(result.status_code, 201, result.content[:300])
        self.assertEqual(result.json()["payment_status"], "unpaid")
        self.assertEqual(result.json()["payment_method"], "chamber")
        booking = Appointment.objects.get()
        update_booking(booking.pk, self.staff, "cancelled")
        self.client.force_login(self.staff)
        self.client.post(f"/operations/patient-payments/{booking.payment.pk}/collect/")
        booking.payment.refresh_from_db()
        self.assertEqual(booking.payment.status, "cancelled")
        self.assertIsNone(booking.payment.paid_at)

    def test_online_verification_and_payment_metrics(self):
        from care.services import reserve
        from care.models import Notification
        data = self.payment_booking_data()
        data.update(chamber=self.chamber, start=self.start, payment_method="online")
        booking = reserve(self.patient, data, require_plan=False)
        self.client.force_login(self.staff)
        self.client.get("/language/en/")
        for decision in ("accept", "collect"):
            self.client.post(f"/operations/patient-payments/{booking.payment.pk}/{decision}/")
        booking.payment.refresh_from_db()
        self.assertEqual(booking.payment.status, "pending")
        self.assertEqual(self.client.get("/dashboard/").context["appointment_totals"]["revenue"], 0)
        self.settle_appointment(booking)
        totals = self.client.get("/dashboard/").context["appointment_totals"]
        self.assertEqual((totals["online"], totals["revenue"], totals["chamber"]), (1, 100, 0))
        self.assertTrue(Notification.objects.filter(user=self.staff, admin_booking=booking, event="payment_success").exists())
        self.assertContains(self.client.get("/notifications/"), "booked and paid online")
        self.client.force_login(self.patient)
        self.assertContains(self.client.get(f"/appointments/{booking.pk}/payment/"), "Payment receipt")

    def test_chamber_guest(self):
        data = self.payment_booking_data()
        path = self.doctor.get_absolute_url() + "book/"
        review = self.client.post(path, {**data, "action":"review"})
        url = self.client.post(path, {**data, "action":"pay", "quote":review.context["quote"]})["Location"]
        self.assertEqual(self.client.get(url.split("?")[0]).status_code, 404)
        self.client.get("/language/bn/")
        self.assertContains(self.client.get(url), "চেম্বারে পরামর্শ ফি")

    def test_appointments_and_ownership(self):
        self.activate_plan()
        self.client.force_login(self.patient)
        self.client.force_login(self.patient)
        data = {
            "chamber": self.chamber.pk,
            "consultation": "In-Clinic Visit",
            "start": self.start.strftime("%Y-%m-%dT%H:%M"),
            "visit": "New patient",
            "name": "Patient",
            "phone": "01700000000",
        }
        url = self.doctor.get_absolute_url() + "book/"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.client.post(url, data)
        self.assertEqual(Appointment.objects.count(), 1)
        obj = Appointment.objects.get()
        self.client.post(f"/appointments/{obj.pk}/confirmed/")
        obj.refresh_from_db()
        self.assertEqual(obj.status, "pending")
        self.client.force_login(self.owner)
        self.client.post(f"/appointments/{obj.pk}/confirmed/")
        obj.refresh_from_db()
        self.assertEqual(obj.status, "pending")
        self.settle_appointment(obj)
        obj.refresh_from_db()
        self.assertEqual(obj.status, "confirmed")

    @override_settings(
        WOO_STORE_URL="https://store.example.invalid", WOO_KEY="test-key", WOO_SECRET="test-secret",
        WOO_WEBHOOK_SECRET="test-webhook", WOO_PAYMENT_METHODS={"stripe"}, WOO_APPOINTMENT_PRODUCT_ID="77",
    )
    def test_appointment_review_and_verified_checkout(self):
        import base64
        import hashlib
        import hmac
        import json
        from unittest.mock import patch

        book = self.doctor.get_absolute_url() + "book/"
        self.client.get("/language/en/")
        profile = self.client.get(self.doctor.get_absolute_url())
        self.assertContains(profile, f"{book}?chamber={self.chamber.pk}")
        self.assertContains(profile, "Next available")
        self.client.force_login(self.patient)
        choice = {
            "chamber": self.chamber.pk, "date": self.start.date().isoformat(),
            "time": self.start.strftime("%H:%M"),
        }
        self.assertEqual(self.client.get(book).context["step"], 1)
        self.assertEqual(self.client.get(book, {"chamber": self.chamber.pk}).context["step"], 2)
        self.assertEqual(self.client.get(book, {"chamber": self.chamber.pk, "date": choice["date"]}).context["step"], 3)
        self.assertEqual(self.client.get(book, choice).context["step"], 4)
        self.client.get("/language/en/")
        data = {
            "chamber": self.chamber.pk, "start": self.start.isoformat(), "name": "Patient",
            "phone": "01712345678", "email": self.patient.email, "message": "Routine consultation",
            "age": "42", "gender": "Male",
            "consultation": "In-Clinic Visit", "visit": "New patient",
        }
        review = self.client.post(book, {**data, "action": "review"})
        self.assertContains(review, "Review your appointment")
        self.assertFalse(Appointment.objects.exists())
        self.assertEqual(self.client.post(book, {**data, "action": "pay", "quote": "invalid"}).status_code, 200)
        self.assertFalse(Appointment.objects.exists())
        response = self.client.post(book, {**data, "action": "pay", "quote": review.context["quote"]})
        checkout = response["Location"]
        booking = Appointment.objects.get()
        self.assertEqual(booking.status, "pending")
        self.assertEqual(booking.email, data["email"])
        self.assertEqual(self.client.get(checkout, {"success": "1"}).status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")
        order = {
            "id": 1000, "status": "pending", "currency": "BDT", "total": "100.00",
            "payment_url": "https://store.example.invalid/checkout/order-pay/1000",
        }
        with patch("billing.woocommerce.request_order", return_value=order) as api:
            self.assertEqual(self.client.post(checkout)["Location"], order["payment_url"])
            self.assertEqual(self.client.post(checkout)["Location"], order["payment_url"])
            self.assertEqual(api.call_count, 1)
            self.assertNotIn("message", api.call_args.kwargs["payload"])
        payload = json.dumps({"id": 1000}).encode()
        signature = base64.b64encode(hmac.new(b"test-webhook", payload, hashlib.sha256).digest()).decode()
        hook = "/payments/woocommerce/webhook/"
        headers = {"HTTP_X_WC_WEBHOOK_TOPIC": "order.updated", "HTTP_X_WC_WEBHOOK_SIGNATURE": signature}
        self.assertEqual(self.client.post(hook, payload, content_type="application/json").status_code, 403)
        capture = {
            **order, "status": "processing", "transaction_id": "appointment-test",
            "date_paid_gmt": timezone.now().isoformat(), "payment_method": "stripe",
            "meta_data": [{"key": "best_doctors_appointment", "value": str(booking.pk)}],
            "line_items": [{"product_id": 77, "quantity": 1, "total": "100.00"}],
        }
        with patch("billing.woocommerce.request_order", return_value=capture) as api:
            self.assertRedirects(self.client.post(checkout, {"action": "check-status"}), checkout)
            api.assert_called_once_with(order_id=1000)
            for _ in range(2):
                self.assertEqual(self.client.post(hook, payload, content_type="application/json", **headers).status_code, 204)
        booking.refresh_from_db()
        self.assertEqual(booking.status, "confirmed")
        self.assertEqual(booking.payment.transaction_id, "appointment-test")
        self.assertEqual(booking.history.count(), 2)
        self.assertContains(self.client.get(checkout), "Your appointment is confirmed.")
        self.assertContains(self.client.get("/dashboard/"), "Routine consultation")
        self.assertContains(self.client.get("/dashboard/"), f"#{booking.pk}")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/dashboard/"), "Routine consultation")
        self.assertEqual(self.client.get(checkout).status_code, 404)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/operations/payments/", {"source": "appointment"}), "appointment-test")
        self.assertContains(self.client.get("/operations/payments/"), "appointment-test")
        self.assertContains(self.client.get(f"/operations/appointments/{booking.pk}/"), "appointment-test")

    @override_settings(
        WOO_STORE_URL="https://store.example.invalid", WOO_KEY="test-key", WOO_SECRET="test-secret",
        WOO_WEBHOOK_SECRET="test-webhook", WOO_PAYMENT_METHODS={"stripe"}, WOO_APPOINTMENT_PRODUCT_ID="77",
    )
    def test_guest_appointment_uses_chamber_fee_and_verified_payment(self):
        import base64
        import hashlib
        import hmac
        import json
        from unittest.mock import patch

        guest = Client()
        guest.get("/language/en/?next=/")
        before_users = User.objects.count()
        booking_url = self.doctor.get_absolute_url() + "book/"
        query = {"chamber": self.chamber.pk, "date": self.start.date().isoformat(), "time": self.start.strftime("%H:%M")}
        page = guest.get(booking_url, query)
        self.assertEqual(page.context["step"], 4)
        self.assertFalse(page.context["form"].fields["email"].required)
        self.assertContains(page, "Age")
        # Account links are optional. Guests still proceed directly to review.
        self.assertContains(page, 'name="action" value="review"')
        self.assertFalse(page.wsgi_request.user.is_authenticated)
        data = {
            "chamber": self.chamber.pk, "start": self.start.isoformat(), "name": "Guest Patient",
            "phone": "01712345678", "email": "guest@example.invalid", "age": "34", "gender": "Female",
            "message": "Recurring headache", "consultation": "In-Clinic Visit", "visit": "New patient",
        }
        review = guest.post(booking_url, {**data, "action": "review"})
        self.assertContains(review, "৳100")
        response = guest.post(booking_url, {**data, "action": "pay", "quote": review.context["quote"]})
        checkout = response["Location"]
        booking = Appointment.objects.get()
        self.assertEqual((booking.patient_id, booking.fee, booking.age, booking.gender, booking.message),
                         (None, 100, 34, "Female", "Recurring headache"))
        duplicate = guest.post(booking_url, {**data, "action": "pay", "quote": review.context["quote"]})
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(guest.get(checkout.split("?", 1)[0]).status_code, 404)
        self.assertEqual(guest.get(checkout).status_code, 200)

        order = {"id": 4040, "status": "pending", "currency": "BDT", "total": "100.00",
                 "payment_url": "https://store.example.invalid/checkout/order-pay/4040"}
        with patch("billing.woocommerce.request_order", return_value=order) as create:
            self.assertEqual(guest.post(checkout)["Location"], order["payment_url"])
            self.assertEqual(create.call_args.kwargs["payload"]["line_items"][0]["product_id"], 77)
            self.assertEqual(create.call_args.kwargs["payload"]["line_items"][0]["total"], "100.00")
        self.assertContains(guest.get(checkout + "&success=1"), "Payment confirmation is pending")
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")
        paid_order = {
            **order, "status": "processing", "transaction_id": "guest-transaction-4040",
            "payment_method": "stripe", "date_paid_gmt": timezone.now().isoformat(),
            "meta_data": [{"key": "best_doctors_appointment", "value": str(booking.pk)}],
            "line_items": [{"product_id": 77, "quantity": 1, "total": "100.00"}],
        }
        payload = json.dumps({"id": 4040}).encode()
        signature = base64.b64encode(hmac.new(b"test-webhook", payload, hashlib.sha256).digest()).decode()
        headers = {"HTTP_X_WC_WEBHOOK_TOPIC": "order.updated", "HTTP_X_WC_WEBHOOK_SIGNATURE": signature}
        with self.captureOnCommitCallbacks(execute=True), patch("billing.woocommerce.request_order", return_value=paid_order):
            for _ in range(2):
                self.assertEqual(guest.post("/payments/woocommerce/webhook/", payload, content_type="application/json", **headers).status_code, 204)
        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.payment.status, booking.payment.transaction_id),
                         ("confirmed", "settled", "guest-transaction-4040"))
        self.assertEqual(booking.payment.history.filter(status="processing").count(), 1)
        self.assertEqual(User.objects.count(), before_users)
        self.assertTrue(any("confirmed" in message.body for message in mail.outbox))
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/dashboard/"), "Guest Patient")
        self.assertContains(self.client.get("/dashboard/"), "34")
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(f"/operations/appointments/{booking.pk}/"), "guest-transaction-4040")

    def test_expired_payment_hold_releases_slot_without_confirming_late_payment(self):
        from care.payments import record_appointment_order
        from care.services import reserve

        self.activate_plan()
        data = {
            "chamber": self.chamber, "start": self.start, "name": "Patient", "phone": "01700000000",
            "consultation": "In-Clinic Visit", "visit": "New patient",
        }
        old = reserve(self.patient, data)
        payment = old.payment
        payment.order_id = 1234
        payment.hold_until = timezone.now() - timedelta(seconds=1)
        payment.save(update_fields=["order_id", "hold_until"])
        new = reserve(self.patient, data)
        with override_settings(WOO_PAYMENT_METHODS={"stripe"}):
            record_appointment_order(1234, {
                "id": 1234, "status": "processing", "total": str(payment.amount), "currency": "BDT",
                "payment_method": "stripe", "transaction_id": "late-appointment",
                "date_paid_gmt": timezone.now().isoformat(),
            })
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual(old.status, "cancelled")
        self.assertEqual(old.payment.status, "refund_required")
        self.assertEqual(new.status, "pending")

    def test_chamber_editor_enforces_current_plan_capacity(self):
        from billing.models import Payment, Plan, Subscription

        self.client.force_login(self.owner)
        data = {
            "name": "Second Chamber", "hospital": self.hospital.pk, "address": "Second Street",
            "location": self.loc.pk, "district": self.loc.district_id, "phone": "01712345678",
            "fee": "250", "active": "on", "whatsapp_access": "disabled",
            "schedules-TOTAL_FORMS": 1, "schedules-INITIAL_FORMS": 0,
            "schedules-0-weekday": 0, "schedules-0-opens": "13:00", "schedules-0-closes": "15:00",
            "closures-TOTAL_FORMS": 0, "closures-INITIAL_FORMS": 0,
        }
        path = "/dashboard/chambers/"
        self.assertEqual(self.client.post(path, data).status_code, 200)
        self.assertEqual(self.doctor.chambers.count(), 1)
        now = timezone.now()
        standard = Subscription.objects.create(
            doctor=self.doctor, plan=Plan.objects.get(code="standard"),
            starts=now - timedelta(days=1), expires=now + timedelta(days=1),
        )
        Payment.objects.create(subscription=standard, reference="standard-test", status="settled", amount=1000)
        self.assertEqual(self.client.post(path, data).status_code, 302)
        self.assertEqual(self.client.post(path, {**data, "name": "Third Chamber"}).status_code, 200)
        self.assertEqual(self.doctor.chambers.count(), 2)
        pro = Subscription.objects.create(
            doctor=self.doctor, plan=Plan.objects.get(code="pro"),
            starts=now - timedelta(minutes=1), expires=now + timedelta(days=2),
        )
        Payment.objects.create(subscription=pro, reference="pro-test", status="settled", amount=1500)
        # Extra capacity never permits a simultaneous shift in another chamber.
        self.assertEqual(self.client.post(path, {**data, "name": "Third Chamber"}).status_code, 200)
        self.assertEqual(self.doctor.chambers.count(), 2)
        third = {**data, "name": "Third Chamber", "schedules-0-opens": "15:00", "schedules-0-closes": "17:00"}
        self.assertEqual(self.client.post(path, third).status_code, 302)
        self.assertEqual(self.doctor.chambers.count(), 3)

    def test_application_and_approval(self):
        data = {
            "name": "Applicant",
            "name_bn": "আবেদনকারী",
            "specialty": self.spec.pk,
            "location": self.loc.pk,
            "division": self.div.pk,
            "district": self.dist.pk,
            "phone": "01700000000",
            "consultation_types": ["Telehealth"],
            "chamber_name": "Sample",
            "address": "Example",
            "opens": "09:00",
            "closes": "12:00",
            "days": ["2"],
            "requested_plan": "basic",
            "registration_id": "TEST-001",
            "review_name": "Applicant",
            "review_email": "applicant@example.invalid",
            "consent": True,
        }
        self.assertEqual(
            self.client.post("/doctor-registration/", data).status_code, 302
        )
        obj = Doctor.objects.get(registration_id="TEST-001")
        self.assertFalse(Doctor.public().filter(pk=obj.pk).exists())
        self.assertFalse(ApplicationForm(data).is_valid())
        self.client.force_login(self.patient)
        self.assertEqual(
            self.client.post(f"/dashboard/moderate/{obj.pk}/approve/").status_code, 403
        )
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/dashboard/"), obj.name_bn)
        self.client.post(f"/dashboard/moderate/{obj.pk}/approve/")
        self.assertTrue(Doctor.public().filter(pk=obj.pk).exists())

    def test_reviews_and_favorites(self):
        self.completed_visit()
        self.client.force_login(self.patient)
        url = self.doctor.get_absolute_url()
        for _ in range(2):
            self.client.post(url + "review/", {"rating": 4, "body": "Test feedback"})
        self.assertEqual(Review.objects.count(), 1)
        self.assertNotContains(self.client.get(url), "Test feedback")
        self.client.post(url + "favorite/")
        self.assertContains(self.client.get("/dashboard/"), "পরীক্ষা")

    def test_api_boundaries(self):
        for key in (
            "doctors",
            "specialties",
            "hospitals",
            "locations",
            "chambers",
            "reviews",
            "blog",
            "services",
        ):
            self.assertEqual(self.client.get("/api/v1/" + key + "/").status_code, 200)
        result = self.client.get("/api/v1/doctors/").json()
        self.assertEqual(result["count"], 1)
        self.assertNotIn("registration_id", result["results"][0])
        self.assertIn(self.client.get("/api/v1/accounts/").status_code, (401, 403))
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get("/api/v1/accounts/").json()["count"], 1)
        self.assertEqual(self.client.get("/dashboard/profile/").status_code, 404)

    def test_blog_visibility_and_contact(self):
        Article.objects.create(name="Draft", slug="draft", body="Draft", kind="blog")
        self.assertEqual(self.client.get("/blog/draft/").status_code, 404)
        Article.objects.update(published=True)
        self.assertEqual(self.client.get("/blog/draft/").status_code, 200)
        self.assertEqual(
            self.client.post(
                "/contact/",
                {
                    "name": "Test",
                    "email": "user@example.invalid",
                    "subject": "Hello",
                    "message": "Hi",
                },
            ).status_code,
            302,
        )

    def test_email_activation(self):
        self.client.post(
            "/accounts/signup/",
            {
                "username": "new",
                "email": "new@example.invalid",
                "password1": "Example-activation-492",
                "password2": "Example-activation-492",
            },
        )
        user = User.objects.get(username="new")
        self.assertFalse(user.is_active)
        self.client.get(mail.outbox[-1].body.split("8000")[-1])
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_slot_choices_remove_reserved_times(self):
        self.activate_plan()
        self.client.force_login(self.patient)
        path = f"/chambers/{self.chamber.pk}/slots/"
        self.assertEqual(self.client.get(path, {"date": "bad"}).status_code, 400)
        day = self.start.date().isoformat()
        self.assertIn("10:00", self.client.get(path, {"date": day}).json()["slots"])
        Appointment.objects.create(
            patient=self.patient,
            chamber=self.chamber,
            start=self.start,
            name="Example",
            phone="01700000000",
            consultation="In-Clinic Visit",
            visit="New patient",
        )
        self.assertNotIn("10:00", self.client.get(path, {"date": day}).json()["slots"])

    def test_profile_edits_stay_pending_and_merge_changed_fields(self):
        from django.forms.models import model_to_dict
        from directory.models import ProfileChange
        from directory.views import EditForm

        self.client.force_login(self.owner)
        data = model_to_dict(self.doctor, fields=EditForm.Meta.fields)
        data = {key: val for key, val in data.items() if val is not None}
        data["degrees"] = "Edited degree"
        self.client.post("/dashboard/profile/", data)
        change = ProfileChange.objects.get()
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.degrees)
        Doctor.objects.filter(pk=self.doctor.pk).update(
            about="Parallel editorial update"
        )
        self.client.force_login(self.staff)
        self.client.post(f"/dashboard/moderate/{change.pk}/accept-change/")
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.degrees, "Edited degree")
        self.assertEqual(self.doctor.about, "Parallel editorial update")

    def test_claim_needs_staff_decision(self):
        from directory.models import OwnershipClaim

        obj = Doctor.objects.create(
            name="Claimable", slug="claimable", specialty=self.spec, status="approved"
        )
        self.client.force_login(self.patient)
        self.client.post(
            "/doctor/claimable/claim/",
            {"registration_number": "TEST-REG", "evidence": "Sample evidence"},
        )
        claim = OwnershipClaim.objects.get()
        decision = f"/dashboard/claims/{claim.pk}/approve/"
        self.assertEqual(self.client.post(decision).status_code, 403)
        self.client.force_login(self.staff)
        self.client.post(decision)
        obj.refresh_from_db()
        self.assertEqual(obj.owner, self.patient)
        self.assertFalse(obj.verified)

    def test_doctors_are_free_and_not_gated_by_paid_visibility(self):
        from directory.search import search

        # Doctors appear in search and manage chambers without needing a paid subscription
        self.assertTrue(search({}).filter(pk=self.doctor.pk).exists())
        self.client.force_login(self.owner)
        res = self.client.get("/dashboard/chambers/")
        self.assertEqual(res.status_code, 200)

    def test_integrated_signup_keeps_application_private(self):
        from directory.models import Doctor

        data = {
            "name": "Doctor application",
            "name_bn": "নমুনা",
            "specialty": self.spec.pk,
            "location": self.loc.pk,
            "division": self.div.pk,
            "district": self.dist.pk,
            "phone": "01700000000",
            "consultation_types": ["Telehealth"],
            "chamber_name": "Test",
            "address": "Test address",
            "opens": "09:00",
            "closes": "12:00",
            "days": ["1"],
            "requested_plan": "basic",
            "registration_id": "INTEGRATED",
            "review_name": "Example",
            "review_email": "review@example.invalid",
            "consent": True,
            "create_account": "on",
            "account-username": "applicant",
            "account-email": "applicant@example.invalid",
            "account-password1": "Example-signup-432",
            "account-password2": "Example-signup-432",
        }
        response = self.client.post("/doctor-registration/", data)
        self.assertEqual(response.status_code, 302)
        doctor = Doctor.objects.get(registration_id="INTEGRATED")
        self.assertEqual(doctor.owner.username, "applicant")
        self.assertFalse(doctor.owner.is_active)
        self.assertEqual(doctor.status, "pending")

    def test_api_review_waits_for_moderation(self):
        self.completed_visit()
        self.client.force_login(self.patient)
        data = {"doctor": self.doctor.pk, "rating": 4, "body": "Example feedback"}
        response = self.client.post("/api/v1/reviews/", data)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client.post("/api/v1/reviews/", data).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/reviews/").json()["count"], 0)
        Review.objects.update(approved=True)
        self.assertEqual(self.client.get("/api/v1/reviews/").json()["count"], 1)

    def test_specialty_directory_medicine_aliases(self):
        from django.core.management import call_command

        general, _ = Specialty.objects.get_or_create(slug="general-medicine", defaults={"name": "General Medicine"})
        call_command("seed_specialties")
        ids = set(Specialty.objects.values_list("pk", flat=True))
        call_command("seed_specialties")
        self.assertEqual(ids, set(Specialty.objects.values_list("pk", flat=True)))
        legacy, _ = Specialty.objects.get_or_create(slug="medicine", defaults={"name": "Medicine"})
        self.doctor.additional_specialties.add(legacy, general)
        items = self.client.get("/specialties/", {"q": "medicine"}).context["items"]
        self.assertFalse(items.filter(pk=legacy.pk).exists())
        for item in (general, legacy):
            doctors = self.client.get(f"/specialties/{item.slug}/").context["doctors"]
            self.assertIn(self.doctor, doctors)
            self.assertEqual(items.get(pk=general.pk).doctor_count, len(doctors))

    def test_additional_specialty_is_discoverable(self):
        other = Specialty.objects.create(name="Second specialty", slug="second")
        self.doctor.additional_specialties.add(other)
        response = self.client.get("/", {"specialty": other.pk})
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertEqual(response.context["specialties"].get(pk=other.pk).total, 1)
        self.assertEqual(self.client.get("/specialties/").context["items"].get(pk=other.pk).doctor_count, 1)
        self.assertContains(
            self.client.get("/specialties/second/"), self.doctor.name_bn
        )

    def test_billing_review_requires_permission_and_matching_receipt(self):
        from billing.models import Payment, Plan, PlanRequest, Subscription

        plan = Plan.objects.get(code="standard")
        plan.monthly_bdt = 500
        plan.save()
        req = PlanRequest.objects.create(doctor=self.doctor, plan=plan, months=2)
        path = f"/operations/billing-requests/{req.pk}/"
        payload = {
            "decision": "process",
            "reference": "TEST-ONLY",
            "amount": "999",
            "verified": "on",
        }
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(path, payload).status_code, 403)
        self.client.force_login(self.staff)
        self.client.post(path, payload)
        self.assertEqual(Subscription.objects.count(), 0)
        payload["amount"] = "1000"
        self.assertEqual(self.client.post(path, payload).status_code, 302)
        self.client.post(path, payload)
        self.assertEqual(Payment.objects.count(), 1)
        renewal = PlanRequest.objects.create(doctor=self.doctor, plan=plan, months=2)
        path = f"/operations/billing-requests/{renewal.pk}/"
        self.client.post(path, payload)
        self.assertEqual(Subscription.objects.count(), 1)
        payload["reference"] = "SECOND-TEST-ONLY"
        self.client.post(path, payload)
        first, second = Subscription.objects.order_by("starts")
        self.assertEqual(first.expires, second.starts)
        self.assertEqual(Subscription.active().count(), 1)

    def test_legacy_pages_and_directory_destinations(self):
        self.assertRedirects(
            self.client.get("/your-doctor/"), "/specialties/", status_code=301
        )
        for path in (
            "/general-pediatrics/",
            "/insurances-accepted/",
            "/shop/",
            "/cart/",
            "/checkout/",
        ):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_newsletter_opt_in_and_unsubscribe(self):
        from publishing.models import Subscriber
        from urllib.parse import urlsplit

        self.client.post("/newsletter/", {"email": "subscriber@example.invalid"})
        subscriber = Subscriber.objects.get()
        self.assertFalse(subscriber.active)
        links = [
            urlsplit(line.split(" ", 1)[1]).path
            for line in mail.outbox[-1].body.splitlines()
        ]
        self.client.post(links[0])
        subscriber.refresh_from_db()
        self.assertTrue(subscriber.active)
        self.client.post(links[1])
        subscriber.refresh_from_db()
        self.assertFalse(subscriber.active)

    def test_closure_blocks_booking_and_slot_selection(self):
        self.activate_plan()
        self.client.force_login(self.patient)
        from directory.models import Closure
        from care.forms import BookingForm

        Closure.objects.create(chamber=self.chamber, date=self.start.date())
        self.assertFalse(self.chamber.available(self.start))
        response = self.client.get(
            f"/chambers/{self.chamber.pk}/slots/",
            {"date": self.start.date().isoformat()},
        )
        self.assertEqual(response.json(), {"slots": []})
        form = BookingForm(
            {
                "chamber": self.chamber.pk,
                "consultation": "In-Clinic Visit",
                "visit": "New patient",
                "name": "Test",
                "phone": "01700000000",
                "start": self.start,
            },
            doctor=self.doctor,
        )
        self.assertFalse(form.is_valid())

    def test_plan_cart_registration_and_checkout(self):
        from billing.models import PlanRequest

        self.client.post("/cart/", {"plan": "standard"})
        self.assertContains(self.client.get("/cart/"), "Standard")
        self.assertRedirects(self.client.post("/checkout/"), "/doctor-registration/")
        self.assertEqual(
            self.client.get("/doctor-registration/")
            .context["form"]
            .initial["requested_plan"],
            "standard",
        )
        self.client.force_login(self.owner)
        self.client.post("/checkout/")
        self.assertEqual(PlanRequest.objects.get().plan.code, "standard")
        self.client.get("/language/en/?next=/cart/")
        self.assertContains(self.client.get("/cart/"), "empty")

    def test_free_patient_cannot_book_or_view_slots(self):
        self.client.force_login(self.patient)
        for url in (self.doctor.get_absolute_url()+"book/", "/api/v1/appointments/"):
            self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertEqual(self.client.get(f"/chambers/{self.chamber.pk}/slots/", {"date": self.start.date()}).status_code, 403)
        self.assertEqual(self.client.post(self.doctor.get_absolute_url()+"review/", {"rating":5,"body":"x"}).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/reviews/", {"doctor":self.doctor.pk,"rating":5,"body":"x"}).status_code, 400)

    def test_patient_authentication_resumes_booking(self):
        from django.test import Client

        url = self.doctor.get_absolute_url() + "book/"
        self.assertContains(self.client.get(url), "নতুন রোগীর নিবন্ধন")
        existing_email = self.patient.email
        for register in (False, True):
            with self.subTest(register=register):
                client = Client()
                client.get("/language/en/")
                start = self.start + timedelta(minutes=30 if register else 0)
                choice = {"chamber": self.chamber.pk, "date": start.date().isoformat(), "time": start.strftime("%H:%M")}
                gate = client.get(url, choice)
                self.assertContains(gate, "Existing Patient Login")
                self.assertContains(gate, "New Patient Registration")
                self.assertEqual(gate.context["fee"], 100)
                target = gate.context["booking_next"]
                expected_fee = 125 if register else 100
                if register:
                    Chamber.objects.filter(pk=self.chamber.pk).update(fee=expected_fee)
                email = "booking-patient@example.invalid" if register else existing_email
                if register:
                    signup = "/accounts/register/patient/"
                    data = {"next": target, "full_name": "New Patient", "email": email,
                            "phone": "01712345678", "password1": "Strong-booking-pass-573",
                            "password2": "Strong-booking-pass-573"}
                    form = client.get(signup, {"next": target}).context["form"]
                    self.assertEqual(list(form.fields), ["full_name", "email", "phone", "password1", "password2"])
                    duplicate = client.post(signup, {**data, "email": existing_email.upper()})
                    self.assertFormError(duplicate.context["form"], "email", "This email already has an account.")
                    self.assertEqual(Appointment.objects.count(), 1)
                    result = client.post(signup, data)
                else:
                    result = client.post("/accounts/login/", {
                        "next": target, "username": email, "password": "Long-patient-pass-293",
                    })
                self.assertRedirects(result, target)
                resumed = client.get(target)
                self.assertEqual(resumed.context["form"].initial["chamber"], self.chamber.pk)
                self.assertEqual(resumed.context["form"].initial["start"], start.replace(tzinfo=None))
                self.assertEqual(resumed.context["fee"], expected_fee)
                if register:
                    self.assertContains(resumed, "The consultation fee changed.")
                data = {"chamber": self.chamber.pk, "start": start.isoformat(), "name": "Test Patient",
                        "email": email, "phone": "01712345678", "message": "Follow up",
                        "age": "35", "gender": "Female",
                        "consultation": "In-Clinic Visit", "visit": "New patient"}
                review = client.post(url, {**data, "action": "review"})
                submit = {**data, "action": "pay", "quote": review.context["quote"]}
                booking = client.post(url, submit)
                self.assertEqual(booking.status_code, 302)
                self.assertTrue(Appointment.objects.filter(patient__email=email, start=start, fee=expected_fee).exists())
                self.assertEqual(client.post(url, submit).status_code, 200)
                self.assertEqual(Appointment.objects.filter(start=start).count(), 1)
                self.assertContains(client.get(target), "This time is no longer available.")
        self.assertEqual(User.objects.filter(email=existing_email).count(), 1)

    def test_payment_review_expiry_and_history_privacy(self):
        from billing.models import PatientPlan, PatientSubscription
        from billing.patients import features
        plan = PatientPlan.objects.create(label="Test plan", price_bdt=250, days=30, instructions="Test")
        self.client.force_login(self.patient)
        response = self.client.post("/api/v1/payments/", {"plan":plan.pk,"reference":"ABC","provider":"Bank","status":"settled","amount":1})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["status"], "pending")
        self.assertEqual(response.json()["amount"], "250.00")
        url = f"/operations/patient-payments/{response.json()['id']}/"
        review = {"amount":"250","checked":"on","decision":"settled"}
        self.assertEqual(self.client.post(url, review).status_code, 403)
        self.assertFalse(features(self.patient))
        self.client.force_login(self.staff)
        self.client.post(url, {**review,"amount":"249"})
        self.assertFalse(features(self.patient))
        self.assertEqual(self.client.post(url, review).status_code, 302)
        self.client.post(url, review)
        self.assertEqual(PatientSubscription.objects.count(), 1)
        self.assertIn("booking", features(self.patient))
        self.client.force_login(self.owner)
        for route in ("payments","patient-subscriptions","notifications"):
            self.assertEqual(self.client.get(f"/api/v1/{route}/").json()["count"],0)
        PatientSubscription.objects.update(expires=timezone.now())
        self.assertFalse(features(self.patient))

    def test_whatsapp_visibility_and_medical_search(self):
        from directory.models import Symptom
        symptom = Symptom.objects.get(slug="chest-pain")
        symptom.specialties.add(self.spec)
        self.assertContains(self.client.get("/diseases/", {"q":"বুকে ব্যথা"}), self.doctor.name_bn)
        self.assertContains(self.client.get("/diseases/", {"q":"বুকে ব্যথা"}), 'role="alert"')
        Doctor.objects.filter(pk=self.doctor.pk).update(whatsapp="01700-000000", whatsapp_access="premium")
        api = f"/api/v1/doctors/{self.doctor.pk}/"
        self.assertEqual(self.client.get(api).json()["whatsapp"], "")
        self.activate_plan()
        self.client.force_login(self.patient)
        self.assertContains(self.client.get(self.doctor.get_absolute_url()), "https://wa.me/8801700000000?text=")
        self.assertEqual(self.client.get(api).json()["whatsapp"], "8801700000000")
        Doctor.objects.filter(pk=self.doctor.pk).update(whatsapp_access="disabled")
        self.assertEqual(self.client.get(api).json()["whatsapp"], "")

    def test_cross_chamber_booking_rejection_reschedule_and_history(self):
        self.activate_plan()
        other = Chamber.objects.create(doctor=self.doctor, name="Second",address="Elsewhere")
        Schedule.objects.create(chamber=other, weekday=self.start.weekday(), opens="09:00",closes="11:15")
        self.client.force_login(self.patient)
        data = {"chamber":self.chamber.pk,"start":self.start.isoformat(),"visit":"New patient","consultation":"In-Clinic Visit","phone":"01700000000","name":"Test","age":34,"gender":"Female"}
        first = self.client.post("/api/v1/appointments/",data)
        self.assertEqual(first.status_code,201,first.content)
        data["chamber"] = other.pk
        self.assertEqual(self.client.post("/api/v1/appointments/",data).status_code,400)
        slots = self.client.get(f"/chambers/{other.pk}/slots/", {"date": self.start.date()}).json()["slots"]
        self.assertNotIn("10:00",slots)
        self.assertNotIn("11:00",slots)
        self.client.force_login(self.owner)
        booking = Appointment.objects.get()
        url = f"/api/v1/appointments/{booking.pk}/transition/"
        self.assertEqual(self.client.post(url,{"status":"rescheduled","start":(self.start+timedelta(minutes=30)).isoformat()}).status_code,400)
        self.settle_appointment(booking)
        self.assertEqual(self.client.post(url,{"status":"rescheduled","start":(self.start+timedelta(minutes=30)).isoformat()}).status_code,200)
        self.assertEqual(booking.history.count(),3)
        self.assertEqual(self.client.post(url,{"status":"no_show"}).status_code,400)
        self.client.force_login(self.patient)
        self.assertEqual(self.client.post("/api/v1/appointments/",data).status_code,201)
        self.client.force_login(self.owner)
        second = Appointment.objects.get(chamber=other)
        self.assertEqual(self.client.post(f"/api/v1/appointments/{second.pk}/transition/",{"status":"rejected"}).status_code,200)

    def test_login_and_membership_pages(self):
        self.assertTrue(self.client.login(username="patient",password="Long-patient-pass-293"))
        for url in ["/dashboard/","/plans/","/about/","/diseases/","/api/v1/favorites/","/api/v1/patient-plans/"]:
            self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.get("/patient-support/").status_code,403)
        self.activate_plan()
        self.assertEqual(self.client.get("/patient-support/").status_code,200)

    def test_refunds_renewals_reports_and_permissions(self):
        from billing.models import PatientSubscription, PaymentTransaction
        from billing.patients import submit_receipt, reconcile_patient, features
        pay = self.activate_plan()
        extra = submit_receipt(self.patient,pay.plan,"Bank","SECOND")
        reconcile_patient(extra.pk,self.staff,"settled",250)
        first, second = PatientSubscription.objects.order_by("starts")
        self.assertEqual(first.expires,second.starts)
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get("/operations/reports/").status_code,403)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/operations/reports/"),"500")
        reconcile_patient(pay.pk,self.staff,"refunded")
        self.assertFalse(features(self.patient))
        self.assertEqual(PaymentTransaction.objects.filter(payment=pay).count(),3)

    def test_reminders_and_calendar_leave(self):
        from django.core.management import call_command
        from directory.models import DoctorLeave
        from care.models import Notification
        from billing.models import PatientSubscription
        self.activate_plan()
        self.client.force_login(self.patient)
        DoctorLeave.objects.create(doctor=self.doctor,date=self.start.date())
        self.assertEqual(self.client.get(f"/chambers/{self.chamber.pk}/slots/",{"date":self.start.date()}).json()["slots"],[])
        self.assertEqual(self.client.get("/dashboard/leave/").status_code,404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/dashboard/leave/").status_code,200)
        appointment=self.completed_visit()
        appointment.status="confirmed"
        appointment.start=timezone.now()+timedelta(hours=3)
        appointment.save()
        PatientSubscription.objects.update(expires=timezone.now())
        before=Notification.objects.count()
        call_command("notify_patients")
        call_command("notify_patients")
        self.assertEqual(Notification.objects.count()-before,2)

    def test_staff_role_and_doctor_crud(self):
        from django.core.management import call_command
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/operations/patient-payments/").status_code, 302)
        call_command("set_staff_role", self.owner.username, "admin")
        self.assertEqual(self.client.get("/operations/patient-plans/").status_code, 200)
        self.assertEqual(self.client.get("/admin/directory/doctor/add/").status_code,200)
        self.client.post(f"/operations/doctors/{self.doctor.pk}/",{"active":"","verified":"","featured":"","seo_description":"","seo_title":""})
        self.assertEqual(self.client.get(self.doctor.get_absolute_url()).status_code,404)

    def test_gateway_adapters_and_callback_safety(self):
        from billing.gateways import GatewayError, StripeGateway, get_gateway
        from billing.models import PatientPlan

        for provider in ("SSLCommerz", "bKash", "Nagad", "Stripe"):
            gw = get_gateway(provider)
            self.assertFalse(gw.is_configured())
            with self.assertRaises(GatewayError):
                gw.verify_callback({})
        with self.assertRaises(GatewayError):
            get_gateway("Unknown")
        self.assertFalse(StripeGateway().verify_signature(b"{}", "t=1,v1=bad"))

        plan = PatientPlan.objects.create(label="GW Plan", price_bdt=300, days=30, instructions="Test")
        self.client.force_login(self.patient)
        res = self.client.post("/payments/initiate/", {"plan": plan.pk, "provider": "SSLCommerz"})
        self.assertRedirects(res, "/plans/")
        cb = self.client.post("/payments/callback/SSLCommerz/", {"reference": "FAKE"})
        self.assertEqual(cb.status_code, 400)

    def test_messaging_channels_unconfigured_safe(self):
        from care.channels import SMSClient, WhatsAppBusinessClient, dispatch_external_notification

        self.assertFalse(WhatsAppBusinessClient().is_configured())
        self.assertFalse(SMSClient().is_configured())
        self.assertEqual(dispatch_external_notification(self.patient, "Hello"), [])

    def test_api_auth_me_register_and_chamber_slots(self):
        self.client.force_login(self.patient)
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["role"], "patient")
        self.assertEqual(me.json()["features"], [])

        self.assertEqual(
            self.client.get(f"/api/v1/chambers/{self.chamber.pk}/slots/", {"date": self.start.date()}).status_code,
            403,
        )
        self.activate_plan()
        me_premium = self.client.get("/api/v1/auth/me/")
        self.assertIn("booking", me_premium.json()["features"])
        slots = self.client.get(f"/api/v1/chambers/{self.chamber.pk}/slots/", {"date": self.start.date()})
        self.assertEqual(slots.status_code, 200)
        self.assertIn("10:00", slots.json()["slots"])

        self.client.logout()
        reg = self.client.post(
            "/api/v1/auth/register/",
            {"username": "apipatient", "email": "apipatient@example.invalid", "password": "Long-password-999"},
        )
        self.assertEqual(reg.status_code, 201)
        self.assertEqual(reg.json()["status"], "activation_pending")

    def test_dashboard_links_and_pending_payments(self):
        from billing.models import PatientPlan
        from billing.patients import submit_receipt

        plan = PatientPlan.objects.create(label="Dash Plan", price_bdt=200, days=30, instructions="Test")
        submit_receipt(self.patient, plan, "bKash", "TRX999")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/dashboard/"), "/dashboard/leave/")
        self.client.force_login(self.staff)
        self.assertContains(self.client.get("/dashboard/"), "TRX999")

    def test_patient_registration_and_doctor_login_pages(self):
        from accounts.models import User

        res = self.client.get("/accounts/register/patient/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "BEST")
        post = self.client.post(
            "/accounts/register/patient/",
            {
                "full_name": "Nadia Rahman",
                "email": "nadia@example.invalid",
                "phone": "01711000000",
                "gender": "Female",
                "password1": "StrongPass-2026!",
                "password2": "StrongPass-2026!",
                "terms": "on",
            },
        )
        self.assertEqual(post.status_code, 302)
        user = User.objects.get(email="nadia@example.invalid")
        self.assertEqual(user.role, "patient")
        self.assertEqual(user.gender, "Female")
        self.assertTrue(user.is_active)

        doc_login = self.client.get("/accounts/login/doctor/")
        self.assertEqual(doc_login.status_code, 200)
        self.assertContains(doc_login, "ডাক্তার লগইন")
        self.client.get("/language/en/?next=/accounts/login/doctor/")
        doc_login = self.client.get("/accounts/login/doctor/")
        self.assertContains(doc_login, "Doctor Sign In")

    def test_multi_symptom_search_suggest_and_patient_tier_branding(self):
        from directory.models import Symptom

        sym = Symptom.objects.create(name="Fever", name_bn="জ্বর", synonyms="high temperature")
        sym.specialties.add(self.spec)

        res = self.client.get("/diseases/", {"q": "Fever, cold and cough"})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, self.doctor.name_bn)

        urgent_res = self.client.get("/diseases/", {"q": "severe chest pain"})
        self.assertEqual(urgent_res.status_code, 200)
        self.assertContains(urgent_res, "জরুরি সতর্কতা")
        self.client.get("/language/en/?next=/diseases/")
        urgent_res = self.client.get("/diseases/", {"q": "severe chest pain"})
        self.assertContains(urgent_res, "Emergency Warning")

        suggest = self.client.get("/api/v1/search/suggest/", {"q": "Fev"})
        self.assertEqual(suggest.status_code, 200)
        self.assertTrue(any(s["label"] == "Fever" for s in suggest.json()["suggestions"]))

        self.client.force_login(self.patient)
        self.client.get("/language/bn/?next=/dashboard/")
        free_dash = self.client.get("/dashboard/")
        self.assertEqual(free_dash.context["patient_tier"], "free")
        self.assertContains(free_dash, "বিনামূল্যের সদস্য")
        self.client.get("/language/en/?next=/dashboard/")
        free_dash = self.client.get("/dashboard/")
        self.assertContains(free_dash, "Free Member")

        self.activate_plan()
        self.client.get("/language/bn/?next=/dashboard/")
        prem_dash = self.client.get("/dashboard/")
        self.assertEqual(prem_dash.context["patient_tier"], "premium")
        self.assertContains(prem_dash, "প্রিমিয়াম সদস্য")
        self.client.get("/language/en/?next=/dashboard/")
        prem_dash = self.client.get("/dashboard/")
        self.assertContains(prem_dash, "Premium Member")


