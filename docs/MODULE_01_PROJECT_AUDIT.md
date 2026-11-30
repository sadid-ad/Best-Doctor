# BEST DOCTORS — Module 01: Complete Project Audit & Root Cause Investigation

**Audit Date:** 2026-12-01  
**Workspace:** `c:\Users\shadi\OneDrive\Desktop\Best Doctor - -`  
**Scope:** Full codebase inspection, authentication & registration root-cause investigation, PostgreSQL database & migration audit, feature completeness audit, security review, and module dependency mapping.

---

## 1. Existing Architecture & Technology Stack

### 1.1 Technology Stack
Observed in `requirements.txt`, `config/settings.py`, and runtime inspection:
- **Backend Framework:** Django `>=5.2.10,<5.3` (`config/settings.py`)
- **API & Schema:** Django REST Framework (`>=3.16,<4`), `drf-spectacular` (`>=0.28,<1`, OpenAPI 3 at `/api/schema/` and `/api/docs/`)
- **Database:** PostgreSQL (`psycopg[binary]>=3.2,<4`) — local instance running **PostgreSQL 18.4** on `127.0.0.1:5432`; optional `LOCAL_SQLITE=1` fallback in `DEBUG` mode (`local.sqlite3`)
- **Static & Media:** WhiteNoise (`>=6.9,<7`), Pillow (`>=11.3`), local Bootstrap 5 & Bootstrap Icons (`static/vendor/`), custom CSS/JS (`static/site.css`, `static/site.js`), `PrivateStorage` (`directory/storage.py`) for verification documents
- **Caching / Rate Limiting:** Django default LocMemCache unless `CACHE_URL` is set (`redis>=5,<8` supported)
- **Web / App Servers:** Waitress (`>=3,<4`), Gunicorn (`>=22,<24`)
- **Sanitization / Parsing:** `defusedxml`, `beautifulsoup4`, `python-dotenv`
- **Frontend:** Server-rendered Django Templates (`templates/`) with bilingual English/Bengali UI switching (`publishing/i18n.py`, `publishing/context.py`)

### 1.2 Application Structure
| App / Module | Responsibility | Key Files |
|---|---|---|
| `config/` | Project settings, root URL routing, DRF API router/viewsets, dashboards, operations console, reports | `settings.py`, `urls.py`, `api.py`, `dashboard.py`, `operations.py`, `reports.py`, `wsgi.py`, `asgi.py` |
| `accounts/` | Custom `User` model (`AUTH_USER_MODEL = "accounts.User"`), patient & legacy signup, activation, profile, rate-limit middleware | `models.py`, `views.py`, `middleware.py`, `admin.py`, `management/commands/set_staff_role.py` |
| `directory/` | Doctors, hospitals, specialties, departments, locations (Division/District/Upazila/Area), chambers, schedules, leave, claims, disease/symptom search | `models.py`, `views.py`, `forms.py`, `search.py`, `conditions.py`, `chambers.py`, `claims.py`, `contact.py`, `private.py`, `moderation.py`, `storage.py` |
| `care/` | Appointments, status history, reviews, favorites, notifications, online consultation sessions & messages, WhatsApp/SMS channel adapters | `models.py`, `views.py`, `forms.py`, `services.py`, `availability.py`, `notifications.py`, `channels.py`, `management/commands/notify_patients.py` |
| `billing/` | Doctor plans/subscriptions/requests & patient plans/payments/subscriptions/transactions + gateway adapters (SSLCommerz, bKash, Nagad, Stripe) | `models.py`, `patients.py`, `gateways.py`, `catalog.py`, `reconciliation.py`, `forms.py`, `views.py` |
| `publishing/` | Bilingual UI strings, articles (blog/services/faq/pages), categories, contact form, newsletter subscribers, navigation links, site settings | `models.py`, `views.py`, `context.py`, `i18n.py` |
| `tests/` | Automated Django test suite (37 tests) | `test_platform.py`, `test_migration.py`, `test_concurrency.py` |

---

## 2. Database Overview (PostgreSQL Inspection)

Inspected directly against the active PostgreSQL database configured in `.env` (`PGHOST=127.0.0.1`, `PGPORT=5432`, `PGDATABASE=bestdoctor`, `PGUSER=bestdoctor`):

- **Connectivity:** Connected successfully to **PostgreSQL 18.4** on `127.0.0.1:5432` (outside sandbox; sandboxed commands block TCP `127.0.0.1` with WinError `10013`).
- **Existing Tables:** 50 tables in `public` schema.
- **Migration Drift (Critical):** `python manage.py showmigrations` reveals **4 unapplied migrations** in PostgreSQL:
  1. `accounts.0004_gender_field` (`[ ]`)
  2. `accounts.0005_user_date_of_birth` (`[ ]`)
  3. `care.0003_consultationsession_consultationmessage` (`[ ]`)
  4. `directory.0010_department_alter_hospital_kind_doctor_department_and_more` (`[ ]`)
- **`makemigrations --check --dry-run`:** Exited `0` (`No changes detected`) — all model definitions match existing migration files; the database simply has not been migrated.
- **Missing Columns & Tables in PostgreSQL:**
  - `accounts_user` is missing `gender` and `date_of_birth` columns.
  - `directory_doctor` is missing `department_id` (and `directory_department` table does not exist).
  - `care_consultationsession` and `care_consultationmessage` tables do not exist.
- **Existing Data Counts (Non-destructive Read):**
  - `accounts_user`: **0** records (no patients, no doctors, no staff/superusers)
  - `directory_doctor`: **0** records
  - `directory_specialty`: **5** records
  - `directory_hospital`: **0** records
  - `directory_division`: **0** records
  - `directory_district`: **0** records
  - `directory_upazila`: **0** records
  - `billing_patientplan`: **0** records
  - `billing_plan`: **3** records
  - `publishing_article`: **7** records
- **Note on `.pgdata` vs `.env`:** `README.md` / `start.ps1` reference a `.pgdata` cluster on port `55439` (PostgreSQL 19), whereas `.env` points to `127.0.0.1:5432` (PostgreSQL 18.4).

---

## 3. Root Cause Investigation: Registration & Login Failures

### 3.1 Why Patient Registration Fails (`/accounts/register/patient/`)
1. **Unapplied Migrations (`ProgrammingError` 500):**
   - `accounts.models.User` defines `gender` and `date_of_birth`, and `PatientSignupForm.save_patient()` (`accounts/views.py`) writes both fields and queries `User.objects.filter(email__iexact=email)`.
   - Because `accounts.0004_gender_field` and `accounts.0005_user_date_of_birth` are unapplied in PostgreSQL, `POST /accounts/register/patient/` crashes with `500 Internal Server Error` (`django.db.utils.ProgrammingError: column accounts_user.gender does not exist`).
2. **Email Activation Blocks Immediate Login & Silently Drops Failures:**
   - `PatientSignupForm.save_patient()` sets `is_active=False` and `awaiting_activation=True`.
   - `send_activation(user)` calls `send_mail(..., fail_silently=True)`. In development (`console.EmailBackend`), the activation link is only printed to the server terminal; in production without SMTP configured, the email is silently discarded.

### 3.2 Why Doctor Registration Fails (`/doctor-registration/`)
1. **Unapplied `directory.0010` Migration (`ProgrammingError` 500 on GET):**
   - `ApplicationForm` (`directory/forms.py`) defines `department = forms.ModelChoiceField(queryset=Department.objects.all(), ...)` and `directory.views.home` / `apply` touch `Doctor` and `Department`.
   - `GET /doctor-registration/` crashes immediately with `500 Internal Server Error` because `directory_department` / `directory_doctor.department_id` do not exist in PostgreSQL.
2. **Empty Location Reference Tables (`Division`, `District`, `Upazila` = 0 rows):**
   - `ApplicationForm` requires `division`, `district`, and `location` (`Upazila`), and `ApplicationForm.clean()` enforces `location.district == district` and `district.division == division`.
   - With 0 rows in `directory_division`, `directory_district`, and `directory_upazila` in PostgreSQL, **no valid doctor registration can be submitted** even after migrations are applied until location data is seeded.
3. **Optional Account Checkbox & Activation:**
   - In `directory/views.py:apply()` and `templates/directory/apply.html`, creating a user account requires checking `create_account` (`name="create_account"`). If unchecked, a `Doctor` record is created with `owner=None` (no login account). If checked, `Signup.save_pending()` creates `is_active=False, awaiting_activation=True` with `role="doctor"`, requiring email activation before login.

### 3.3 Why Login Fails & Displays `"Please check your credentials and try again."`
1. **Zero Users in PostgreSQL `accounts_user`:**
   - `accounts_user` currently contains `0` rows because registrations have failed or been run against a different database (`local.sqlite3` / tests).
2. **Unapplied `accounts` Migrations (`ProgrammingError` 500 on POST):**
   - `POST /accounts/login/` against PostgreSQL currently raises `500 ProgrammingError: column accounts_user.gender does not exist` when `ModelBackend` queries `User`.
3. **Username-Only Authentication vs. "Username or Email" UI:**
   - `config/settings.py` does not define `AUTHENTICATION_BACKENDS`, so Django uses `django.contrib.auth.backends.ModelBackend`, which authenticates **only by `username`** (`USERNAME_FIELD = "username"` on `AbstractUser`), **not by `email`**.
   - However, `templates/registration/login.html` and `templates/registration/doctor_login.html` label the field **`Username or Email`**.
   - Worse, `PatientSignupForm` **does not collect a `username`**—it silently derives one from the email local part (`email.split("@")[0].replace(".", "_")[:30]`). A patient who registers with an email and attempts to sign in with that email fails `ModelBackend.authenticate()`.
4. **Hardcoded Generic Error Message in Templates:**
   - Both `templates/registration/login.html` (lines 37–42) and `templates/registration/doctor_login.html` (lines 39–44) render:
     ```html
     {% if form.errors %}
     <div class="alert alert-danger" role="alert">
       ... Please check your credentials and try again.
     </div>
     {% endif %}
     ```
   - This suppresses Django's actual `form.non_field_errors` (e.g., `"This account is inactive."` for unactivated accounts vs. invalid credentials), making every login failure—including unactivated accounts and email-as-username attempts—show `"Please check your credentials and try again."`.
5. **Doctor Login Route Uses Unfiltered `LoginView`:**
   - `/accounts/login/doctor/` (`config/urls.py` line 71) uses `LoginView.as_view(template_name="registration/doctor_login.html")` without checking `user.role == "doctor"`, and redirects to `/dashboard/`.

---

## 4. Existing Feature Audit

### 4.1 Fully Implemented (Verified in Code & SQLite Test Suite)
- **Automated Test Suite:** 37 tests in `tests/` (`36 passed, 1 skipped` PostgreSQL-only concurrency test when run with `LOCAL_SQLITE=1`).
- **Directory Search & Filtering (`directory/search.py`, `directory/views.py`):** Compound filtering by keyword, specialty, hospital, division/district/upazila, designation, gender, consultation type, fee range, availability, sorting, and pagination.
- **Disease & Symptom Search (`directory/conditions.py`):** Bilingual symptom/disease matching, urgent emergency detection, autocomplete at `/api/v1/search/suggest/`, and `seed_medical_search` command.
- **Chamber & Schedule Management (`directory/chambers.py`, `care/availability.py`):** Unlimited doctor chambers, weekly schedules, closures, leave dates, and half-hour slot calculation (`/chambers/<pk>/slots/`).
- **Appointment Booking & Lifecycle (`care/services.py`, `care/views.py`):** Concurrent-safe slot reservation (`UniqueConstraint` + `select_for_update`), status transitions (`pending`, `confirmed`, `cancelled`, `completed`, `rejected`, `no_show`), and `AppointmentStatusHistory`.
- **Reviews & Favorites (`care/views.py`, `care/services.py`):** Completed-visit-gated reviews with sub-ratings, moderation queue, reporting, and patient favorites.
- **Patient Billing & Entitlements (`billing/patients.py`, `billing/models.py`):** `PatientPlan`, `PatientPayment`, `PatientSubscription`, `PaymentTransaction`, manual receipt submission and staff reconciliation (`/operations/patient-payments/<pk>/`), feature gating (`booking`, `availability`, `direct_contact`, etc.).
- **Dashboards & Operations (`config/dashboard.py`, `config/operations.py`, `config/reports.py`):** Role-aware `/dashboard/`, staff `/operations/` CRUD, `/operations/reports/`, doctor moderation, and profile change review.
- **Bilingual UI & Publishing (`publishing/`):** EN/BN language switcher, blog/services/FAQ/pages, contact form, newsletter double opt-in, editable header/footer navigation links.
- **REST API (`config/api.py`):** Versioned `/api/v1/` endpoints, DRF token auth (`/api/v1/auth/token/`), OpenAPI schema & Swagger UI (`/api/schema/`, `/api/docs/`).

### 4.2 Partially Implemented
- **Payment Gateways (`billing/gateways.py`):** Adapter classes exist for SSLCommerz, bKash, Nagad, and Stripe, with `/payments/initiate/` and `/payments/callback/<provider>/` endpoints, but `initiate()`, `verify_callback()`, and `refund()` raise `GatewayError("... requires live merchant integration.")` (no live HTTP calls or merchant credentials).
- **WhatsApp Business & SMS Notifications (`care/channels.py`):** `WhatsAppBusinessClient` and SMS adapter exist, but require external `WHATSAPP_API_TOKEN` / `SMS_GATEWAY_URL` credentials; otherwise notifications remain in-app (`care.Notification`) and email.
- **Online Consultation Sessions (`care/views.py:consultation_session`, `care/models.py`):** Models (`ConsultationSession`, `ConsultationMessage`) and view/template exist, but the migration (`care.0003`) is unapplied in PostgreSQL.

### 4.3 Implemented but Broken (in Current PostgreSQL Environment)
- **Homepage (`/`), Doctor Registration (`/doctor-registration/`):** 500 `ProgrammingError` due to unapplied `directory.0010` migration (`directory_department` / `directory_doctor.department_id`).
- **Patient Registration (`/accounts/register/patient/`) & Login (`/accounts/login/`):** 500 `ProgrammingError` due to unapplied `accounts.0004` & `accounts.0005` migrations (`accounts_user.gender`, `accounts_user.date_of_birth`).
- **Email-based Login:** Broken by design—UI prompts for "Username or Email" while `ModelBackend` only checks `username`, and `PatientSignupForm` hides/auto-generates `username`.
- **Doctor Registration Location Selection:** Blocked by empty `Division`, `District`, and `Upazila` tables in PostgreSQL.
- **Consultation Sessions:** Broken on PostgreSQL until `care.0003` is applied.

### 4.4 Not Implemented
- Email-or-username custom `AuthenticationBackend` (or `email` login support).
- Surface of specific activation-pending errors on the login page (currently masked by hardcoded `"Please check your credentials and try again."`).
- Live merchant gateway HTTP integrations (SSLCommerz/bKash/Nagad/Stripe).

---

## 5. Identified Bugs & Security Concerns

### 5.1 Bugs
1. **Unapplied migrations in PostgreSQL** (`accounts.0004`, `accounts.0005`, `care.0003`, `directory.0010`) causing 500 errors across homepage, auth, and doctor registration.
2. **Email login mismatch:** Login templates advertise `"Username or Email"`, `PatientSignupForm` does not ask for `username`, but `ModelBackend` only authenticates by `username`.
3. **Hardcoded error banner in `login.html` & `doctor_login.html`:** Masks `AuthenticationForm` errors (e.g., inactive/unactivated user vs. wrong password).
4. **Silent activation email failure:** `send_activation()` uses `fail_silently=True`, hiding SMTP/configuration errors.
5. **Empty geographic & plan seed data in PostgreSQL:** `Division`, `District`, `Upazila`, `Department`, and `PatientPlan` have 0 rows, preventing doctor registration and patient plan selection.

### 5.2 Security Concerns
1. **Missing Rate Limiting on `/accounts/register/patient/`:** `accounts/middleware.py:FormRateLimit` rate-limits `/accounts/signup/`, `/accounts/login/`, and `/doctor-registration/`, **but omits `/accounts/register/patient/`** and `/accounts/login/doctor/`.
2. **Single-Process LocMemCache Rate Limiting:** Without `CACHE_URL` (Redis), `FormRateLimit` and DRF throttling use per-process memory, which does not share state across multiple Gunicorn/Waitress workers.
3. **Honeypot / Bot Protection:** `ApplicationForm` has `website_check`, but `PatientSignupForm` and `LoginView` have no bot/CAPTCHA or rate-limit protection on `/accounts/register/patient/`.
4. **Account Enumeration via `clean_email`:** `PatientSignupForm.clean_email()` and `Signup.clean_email()` explicitly disclose `"This email already has an account."` (acceptable UX trade-off if rate-limited, but currently `/accounts/register/patient/` is unthrottled).
5. **Sensitive `.env` Hygiene:** Ensure `.env` (containing `PGPASSWORD` and `DJANGO_SECRET_KEY`) remains excluded from version control and never committed.

---

## 6. Recommended Solutions & Files Needing Modification

### 6.1 Immediate / Module 02 (Database & Authentication Repair)
1. **Apply pending migrations to PostgreSQL** (`python manage.py migrate`) without dropping or deleting existing data.
2. **Seed geographic & baseline data** (Divisions, Districts, Upazilas, Specialties/Departments, PatientPlans) so doctor registration and patient plans work on PostgreSQL.
3. **Implement Email-or-Username Authentication Backend (`accounts/backends.py` or `accounts/auth.py`):**
   - Subclass `ModelBackend` to look up `User` by `username__iexact` OR `email__iexact`, verify password, and check `user_can_authenticate(user)`.
   - Register in `config/settings.py` via `AUTHENTICATION_BACKENDS`.
4. **Fix Login Error Display & Activation Feedback:**
   - Update `templates/registration/login.html` and `templates/registration/doctor_login.html` to render `{{ form.non_field_errors }}` (or clear activation-pending guidance with a link to `/accounts/resend/`) instead of masking all errors with `"Please check your credentials and try again."`.
5. **Update `FormRateLimit` (`accounts/middleware.py`):**
   - Add `/accounts/register/patient/` and `/accounts/login/doctor/` to `FormRateLimit.limits`.
6. **Verify Activation Flow (`accounts/views.py`, `config/settings.py`):**
   - Ensure activation links work end-to-end and log/handle email delivery failures cleanly in non-debug environments.

### 6.2 Files Identified for Modification (Next Module)
- `accounts/backends.py` (new) — Email-or-username authentication backend
- `config/settings.py` — Configure `AUTHENTICATION_BACKENDS`
- `accounts/middleware.py` — Add `/accounts/register/patient/` and `/accounts/login/doctor/` to `FormRateLimit.limits`
- `accounts/views.py` — Improve activation/login error handling and `patient_signup` / `signup` consistency
- `templates/registration/login.html` & `templates/registration/doctor_login.html` — Display `form.non_field_errors` / inactive account message properly
- `tests/test_platform.py` — Add regression tests for email-or-username login, patient registration, doctor registration with account, and unactivated account login error

---

## 7. Module-Wise Implementation Dependencies

```text
Module 01: Project Audit & Root Cause Investigation (DONE)
   │
   ▼
Module 02: Database Migration Sync & Authentication Repair
   ├── Apply unapplied PostgreSQL migrations (accounts 0004-0005, care 0003, directory 0010)
   ├── Seed Division / District / Upazila / Department / PatientPlan baseline data
   ├── Add Email-or-Username AuthenticationBackend + fix login templates & rate limits
   └── Verify patient registration, doctor registration, activation, and login end-to-end
   │
   ├──▶ Module 03: Directory & Doctor Onboarding Polish (locations, claims, moderation)
   ├──▶ Module 04: Patient Care, Appointments & Online Consultations (care.0003 + reminders)
   └──▶ Module 05: Billing, Live Gateways & Production Hardening (Redis cache, SMTP, gateways)
```

---

## 8. Risks & Dependencies
- **PostgreSQL Version / Cluster Split:** `.env` uses PostgreSQL 18.4 on port `5432`, while `.pgdata` / `start.ps1` references PostgreSQL 19 on port `55439`. Keep `.env` aligned with the active PostgreSQL 18.4 service so migrations and runtime queries target the same database.
- **Non-Destructive Migration:** Running `python manage.py migrate` on PostgreSQL only adds missing columns (`gender`, `date_of_birth`, `department_id`) and missing tables (`directory_department`, `care_consultationsession`, `care_consultationmessage`); it preserves all existing records (5 specialties, 3 plans, 7 articles).
- **Email Delivery Dependency:** With `is_active=False` on registration, production requires valid SMTP credentials (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`) or users will remain unable to activate their accounts.
