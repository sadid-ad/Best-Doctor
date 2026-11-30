from django.core import mail
from django.test import TestCase, override_settings
from accounts.models import User
from directory.models import Doctor, Specialty


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class Module02AuthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spec, _ = Specialty.objects.get_or_create(
            slug="cardiology",
            defaults={"name": "Cardiology", "name_bn": "কার্ডিওলজি"},
        )
        cls.admin_user = User.objects.create_superuser(
            "superadmin", "superadmin@example.invalid", "AdminPass-2026!"
        )

    def _activate_from_last_email(self):
        self.assertTrue(mail.outbox, "Expected an activation email to be sent.")
        path = mail.outbox[-1].body.split("8000")[-1].strip()
        return self.client.get(path)

    def test_patient_registration_activation_and_login_by_username_and_email(self):
        # 1. Register new patient
        res = self.client.post(
            "/accounts/register/patient/",
            {
                "full_name": "Rahim Uddin",
                "username": "rahim_u",
                "email": "rahim@example.invalid",
                "phone": "+8801711000001",
                "gender": "Male",
                "password1": "PatientPass-2026!",
                "password2": "PatientPass-2026!",
                "terms": "on",
            },
        )
        self.assertEqual(res.status_code, 302)

        # 2. Confirm patient record exists with hashed password and is immediately active
        patient = User.objects.get(username="rahim_u")
        self.assertEqual(patient.email, "rahim@example.invalid")
        self.assertEqual(patient.role, "patient")
        self.assertTrue(patient.check_password("PatientPass-2026!"))
        self.assertNotEqual(patient.password, "PatientPass-2026!")
        self.assertTrue(patient.is_active)
        self.assertFalse(patient.awaiting_activation)

        # 9. Test incorrect password
        bad_pw = self.client.post(
            "/accounts/login/",
            {"username": "rahim_u", "password": "WrongPassword123!"},
        )
        self.assertEqual(bad_pw.status_code, 200)
        self.assertContains(bad_pw, "Invalid username/email or password")

        # 5 & 15. Login using patient username + dashboard redirect
        login_user = self.client.post(
            "/accounts/login/",
            {"username": "rahim_u", "password": "PatientPass-2026!"},
        )
        self.assertRedirects(login_user, "/dashboard/")

        # 14. Test logout
        logout_res = self.client.post("/accounts/logout/")
        self.assertEqual(logout_res.status_code, 302)

        # 6. Login using patient email (case-insensitive) + block unauthorized admin next=
        login_email = self.client.post(
            "/accounts/login/",
            {
                "username": "RAHIM@EXAMPLE.INVALID",
                "password": "PatientPass-2026!",
                "next": "/admin/",
            },
        )
        self.assertRedirects(login_email, "/dashboard/")

    def test_doctor_registration_activation_and_login_by_username_and_email(self):
        # 3. Register new doctor
        res = self.client.post(
            "/accounts/register/doctor/",
            {
                "full_name": "Dr. Ayesha Siddiqua",
                "username": "dr_ayesha",
                "email": "ayesha@example.invalid",
                "phone": "+8801811000002",
                "degrees": "MBBS, FCPS",
                "specialty": self.spec.pk,
                "registration_id": "BMDC-99881",
                "experience": "7",
                "password1": "DoctorPass-2026!",
                "password2": "DoctorPass-2026!",
            },
        )
        self.assertEqual(res.status_code, 302)

        # 4. Confirm doctor user and pending Doctor profile
        doc_user = User.objects.get(username="dr_ayesha")
        self.assertEqual(doc_user.role, "doctor")
        self.assertFalse(doc_user.is_active)
        doctor = Doctor.objects.get(owner=doc_user)
        self.assertEqual(doctor.status, "pending")
        self.assertFalse(doctor.verified)
        self.assertFalse(Doctor.public().filter(pk=doctor.pk).exists())

        # Doctor cannot log in while pending admin approval
        pending_login = self.client.post(
            "/accounts/login/doctor/",
            {"username": "dr_ayesha", "password": "DoctorPass-2026!"},
        )
        self.assertEqual(pending_login.status_code, 200)
        self.assertContains(pending_login, "pending admin approval")

        # Admin approves doctor from dashboard
        self.client.force_login(self.admin_user)
        approve_res = self.client.post(f"/dashboard/moderate/{doctor.pk}/approve/")
        self.assertEqual(approve_res.status_code, 302)
        self.client.post("/accounts/logout/")

        doc_user.refresh_from_db()
        doctor.refresh_from_db()
        self.assertTrue(doc_user.is_active)
        self.assertEqual(doctor.status, "approved")
        self.assertTrue(doctor.verified)

        # 7 & 16. Login using doctor username
        res_u = self.client.post(
            "/accounts/login/doctor/",
            {"username": "dr_ayesha", "password": "DoctorPass-2026!"},
        )
        self.assertRedirects(res_u, "/dashboard/")
        self.client.post("/accounts/logout/")

        # 8. Login using doctor email
        res_e = self.client.post(
            "/accounts/login/doctor/",
            {"username": "ayesha@example.invalid", "password": "DoctorPass-2026!"},
        )
        self.assertRedirects(res_e, "/dashboard/")

    def test_duplicate_username_and_email_rejected(self):
        User.objects.create_user(
            "existing_u", "existing@example.invalid", "ValidPass-2026!"
        )
        dup_email = self.client.post(
            "/accounts/register/patient/",
            {
                "full_name": "Dup Email",
                "username": "unique_u",
                "email": "existing@example.invalid",
                "phone": "+8801700000001",
                "password1": "ValidPass-2026!",
                "password2": "ValidPass-2026!",
                "terms": "on",
            },
        )
        self.assertEqual(dup_email.status_code, 200)
        self.assertContains(dup_email, "This email already has an account.")

        dup_user = self.client.post(
            "/accounts/register/patient/",
            {
                "full_name": "Dup User",
                "username": "existing_u",
                "email": "unique@example.invalid",
                "phone": "+8801700000002",
                "password1": "ValidPass-2026!",
                "password2": "ValidPass-2026!",
                "terms": "on",
            },
        )
        self.assertEqual(dup_user.status_code, 200)
        self.assertContains(dup_user, "This username is already taken.")

    def test_admin_login_and_password_reset_routes(self):
        # 17. Admin login
        res = self.client.post(
            "/accounts/login/",
            {"username": "superadmin@example.invalid", "password": "AdminPass-2026!"},
        )
        self.assertRedirects(res, "/dashboard/")
        self.client.post("/accounts/logout/")

        # Password reset route (/accounts/password-reset/ and /accounts/password_reset/)
        self.assertEqual(self.client.get("/accounts/password-reset/").status_code, 200)
        self.assertEqual(self.client.get("/accounts/password_reset/").status_code, 200)
        self.assertEqual(self.client.get("/accounts/register/").status_code, 302)

    def test_admin_panel_login_and_create_new_admin(self):
        # Patient cannot log in via admin login page
        patient = User.objects.create_user(
            "regular_patient",
            "regpatient@example.invalid",
            "PatientPass-2026!",
            role="patient",
            is_active=True,
        )
        denied = self.client.post(
            "/accounts/login/admin/",
            {"username": "regular_patient", "password": "PatientPass-2026!"},
        )
        self.assertEqual(denied.status_code, 200)
        self.assertContains(denied, "does not have Admin privileges")

        # Patient cannot access /dashboard/create-admin/
        self.client.force_login(patient)
        self.assertEqual(self.client.get("/dashboard/create-admin/").status_code, 403)
        self.client.post("/accounts/logout/")

        # Admin logs in via /accounts/login/admin/
        ok = self.client.post(
            "/accounts/login/admin/",
            {"username": "superadmin@example.invalid", "password": "AdminPass-2026!"},
        )
        self.assertRedirects(ok, "/dashboard/")
        dash = self.client.get("/dashboard/")
        self.assertContains(dash, "/dashboard/create-admin/")

        # Admin creates a new admin via /dashboard/create-admin/
        created = self.client.post(
            "/dashboard/create-admin/",
            {
                "first_name": "New",
                "last_name": "Admin",
                "username": "new_admin_u",
                "email": "newadmin@example.invalid",
                "phone": "+8801711000099",
                "password1": "NewAdminPass-2026!",
                "password2": "NewAdminPass-2026!",
            },
        )
        self.assertRedirects(created, "/dashboard/")
        new_admin = User.objects.get(username="new_admin_u")
        self.assertEqual(new_admin.role, "admin")
        self.assertTrue(new_admin.is_staff)
        self.assertTrue(new_admin.is_active)

        # New admin can sign in via /accounts/login/admin/
        self.client.post("/accounts/logout/")
        new_login = self.client.post(
            "/accounts/login/admin/",
            {"username": "newadmin@example.invalid", "password": "NewAdminPass-2026!"},
        )
        self.assertRedirects(new_login, "/dashboard/")

    def test_admin_panel_add_accept_and_delete_doctor_and_sample_seed(self):
        from django.core.management import call_command
        from directory.models import Hospital, Upazila

        hosp = Hospital.objects.create(name="Sample Medical Hospital", slug="sample-medical-hospital")
        loc = Upazila.objects.first()

        # Run seed_sample_doctors command
        call_command("seed_sample_doctors")
        self.assertTrue(Doctor.objects.filter(name="Dr. Mahfuzur Rahman", status="approved").exists())
        self.assertTrue(Doctor.objects.filter(name="Dr. Nusrat Jahan Chowdhury", status="approved").exists())
        docs_page = self.client.get("/doctors/")
        self.assertContains(docs_page, "ডা. মাহফুজুর রহমান")
        self.assertContains(docs_page, "ডা. নুসরাত জাহান চৌধুরী")
        detail1 = self.client.get("/doctor/dr-mahfuzur-rahman/")
        self.assertEqual(detail1.status_code, 200)
        self.assertContains(detail1, "Evercare Hospital Dhaka")

        # Patient cannot access add or delete doctor endpoints
        patient = User.objects.create_user(
            "pat_no_doc_mgmt", "patnodoc@example.invalid", "PatientPass-2026!", role="patient", is_active=True
        )
        self.client.force_login(patient)
        self.assertEqual(self.client.get("/dashboard/doctors/add/").status_code, 403)
        self.client.post("/accounts/logout/")

        # Admin logs in and adds a new doctor via Part 1
        self.client.force_login(self.admin_user)
        add_res = self.client.post(
            "/dashboard/doctors/add/",
            {
                "full_name": "Dr. Tariq Hasan",
                "username": "dr_tariq",
                "email": "tariq@example.invalid",
                "phone": "+8801711998877",
                "password": "DoctorAdminPass-2026!",
                "specialty": self.spec.pk,
                "hospital": hosp.pk,
                "location": loc.pk if loc else "",
                "designation": "Consultant Cardiologist",
                "degrees": "MBBS, MD",
                "experience": "9",
                "registration_id": "BMDC-77112",
                "min_fee": "1000",
                "max_fee": "1200",
            },
        )
        self.assertRedirects(add_res, "/dashboard/")
        created_doc = Doctor.objects.get(name="Dr. Tariq Hasan")
        self.assertEqual(created_doc.status, "approved")
        self.assertTrue(created_doc.chambers.filter(hospital=hosp).exists())

        # Hospital page shows the doctor
        hosp_page = self.client.get(f"/hospitals/{hosp.slug}/")
        self.assertContains(hosp_page, "Dr. Tariq Hasan")

        # Admin deletes the doctor via Part 3
        del_res = self.client.post(f"/dashboard/doctors/{created_doc.pk}/delete/")
        self.assertRedirects(del_res, "/dashboard/")
        self.assertFalse(Doctor.objects.filter(pk=created_doc.pk).exists())
        self.assertFalse(User.objects.filter(username="dr_tariq").exists())
