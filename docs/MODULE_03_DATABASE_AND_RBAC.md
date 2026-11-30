# BEST DOCTORS — Module 03: Database Architecture & Role-Based Access Control (RBAC)

**Completion Date:** 2026-12-01  
**Scope:** 3-role consolidation (`ADMIN`, `DOCTOR`, `PATIENT`), `PatientProfile` entity, centralized RBAC (`accounts/rbac.py`), object-level ownership hardening, Django Admin enhancements, non-destructive PostgreSQL migration (`accounts.0006`), and end-to-end registration/login/permission verification.

---

## 1. Final Application Role Structure

The platform enforces **only three** application-level roles (`accounts.models.User.ROLE_CHOICES` and `accounts.rbac.ALLOWED_ROLES`):

1. **`admin` (`ADMIN`)** — Full platform management via `/dashboard/`, `/operations/`, and `/admin/`. Assigned via `is_superuser=True` or `python manage.py set_staff_role <username> admin` (Django group `"Best Doctor admin"`).
2. **`doctor` (`DOCTOR`)** — Service providers who register, manage their own `Doctor` profile, manage unlimited `Chamber`s, `Schedule`s, `Closure`s, `DoctorLeave`, and transition their own appointments. **No paid subscription is required for doctors.**
3. **`patient` (`PATIENT`)** — Healthcare seekers who register, get a `PatientProfile`, browse/search doctors/diseases/specialties/hospitals, and hold either **Free** (default) or **Premium** membership via `PatientSubscription`.

- **Removed Roles:** `moderator` and any separate Super Admin application role or `"Best Doctor moderator"` group have been removed. Django's internal `is_superuser` / `is_staff` / `Group` / `Permission` mechanisms remain intact.

---

## 2. Database Entity List & Relationships

### 2.1 Entity Relationship Diagram (Implemented)

```mermaid
erDiagram
    User ||--o| PatientProfile : "patient_profile (1:1)"
    User ||--o| Doctor : "owner (1:1)"
    User ||--o{ Appointment : "patient"
    User ||--o{ Review : "patient"
    User ||--o{ Favorite : "patient"
    User ||--o{ Notification : "user"
    User ||--o{ PatientPayment : "patient"

    Department ||--o{ Specialty : "specialties"
    Department ||--o{ Doctor : "doctors"
    Specialty ||--o{ Doctor : "primary specialty"
    Doctor }o--o{ Specialty : "additional_specialties"
    Hospital ||--o{ Doctor : "primary hospital"
    Division ||--o{ District : "districts"
    District ||--o{ Upazila : "upazilas"
    Upazila ||--o{ Area : "areas"
    Upazila ||--o{ Doctor : "location"

    Doctor ||--o{ Chamber : "chambers"
    Doctor ||--o{ DoctorLeave : "leave_dates"
    Hospital ||--o{ Chamber : "chambers"
    Chamber ||--o{ Schedule : "schedules"
    Chamber ||--o{ Closure : "closures"
    Chamber ||--o{ Appointment : "appointments"

    Appointment ||--o{ AppointmentStatusHistory : "history"
    Appointment ||--o| Review : "review"
    Appointment ||--o| ConsultationSession : "session"
    ConsultationSession ||--o{ ConsultationMessage : "messages"

    Disease }o--o{ Symptom : "symptoms"
    Disease }o--o{ Specialty : "specialties"
    Symptom }o--o{ Specialty : "specialties"

    PatientPlan ||--o{ PatientPayment : "payments"
    PatientPayment ||--o| PatientSubscription : "subscription"
    PatientPayment ||--o{ PaymentTransaction : "transactions"
```

### 2.2 Key Models by App
- **`accounts`:** `User` (custom `AUTH_USER_MODEL`), `PatientProfile` (`OneToOneField` to `User`, auto-created/synced for `role="patient"` via `post_save` signal).
- **`directory`:** `Division`, `District`, `Upazila`, `Area`, `Department`, `Specialty`, `Hospital`, `Doctor`, `Chamber`, `Schedule`, `Closure`, `DoctorLeave`, `Disease`, `Symptom`, `OwnershipClaim`, `ProfileChange`.
- **`care`:** `Appointment` (with `one_active_chamber_slot` `UniqueConstraint` and `fee` snapshot), `AppointmentStatusHistory`, `Review` (with `one_legacy_patient_review` `UniqueConstraint`), `Favorite`, `Notification`, `ConsultationSession`, `ConsultationMessage`.
- **`billing`:** `PatientPlan`, `PatientPayment` (`one_settled_patient_receipt` `UniqueConstraint`), `PatientSubscription`, `PaymentTransaction` (plus legacy `Plan`, `Subscription`, `Payment`, `PlanRequest` for historical doctor records; doctors are never charged).
- **`publishing`:** `Category`, `Article`, `Contact`, `Subscriber`, `Setting`, `NavigationLink`.

---

## 3. Patient Free vs. Premium Membership Architecture

- **Free Membership (Default):** All active patients without an active settled `PatientSubscription` have Free access (doctor search, disease/symptom search, specialty/hospital discovery, doctor profiles, fees, schedules, reviews, and public WhatsApp links).
- **Premium Membership:** Governed by `PatientPlan` feature flags (`booking`, `availability`, `history`, `direct_contact`, `enhanced_profile`, `priority`, `support`), `PatientPayment`, `PatientSubscription` (`starts`, `expires`), and `PaymentTransaction`.
- **Backend Enforcement:** `billing/patients.py` (`features(user)`, `active_subscription(user)`, `is_premium_patient(user)`) enforces that only active `role="patient"` users with an unexpired settled `PatientSubscription` receive Premium features. Expired subscriptions automatically lose Premium access.

---

## 4. RBAC & Security Rules

- **Centralized RBAC (`accounts/rbac.py`):**
  - `role_required(*roles)` decorator enforces `is_authenticated`, `is_active`, and exact role membership (`403 PermissionDenied` otherwise).
  - `IsAdminRole`, `IsDoctorRole`, `IsPatientRole` DRF permission classes.
- **View & Object-Level Protection:**
  - Doctor management routes (`/dashboard/profile/`, `/dashboard/chambers/`, `/dashboard/leave/`) enforce `@role_required("doctor")` and `owner=request.user`.
  - Appointment transitions (`care/services.py:update_booking`), consultation sessions (`care/views.py:consultation_session`), and DRF viewsets (`config/api.py`) enforce patient/doctor/staff ownership.
  - Admin/Operations routes (`/operations/`, `/admin/`) enforce `is_active` and `is_staff` / `is_superuser` + Django model permissions.
- **Admin Panel (`accounts/admin.py`, `billing/admin.py`, `directory/admin.py`, `care/admin.py`, `publishing/admin.py`):**
  - Configured `list_display`, `list_filter`, `search_fields`, and `readonly_fields` for sensitive financial/audit records (`PatientPayment`, `PatientSubscription`, `PaymentTransaction`, `Appointment`, `Review`, `Contact`).

---

## 5. Database Migration Details

- **Migration Created & Applied:** `accounts/migrations/0006_user_updated_at_alter_user_role_patientprofile.py`
  - Added `User.updated_at` (`auto_now=True`).
  - Altered `User.role` choices to `("patient", "Patient")`, `("doctor", "Doctor")`, `("admin", "Admin")` with `db_index=True`.
  - Created `accounts_patientprofile` table (`PatientProfile`).
  - `RunPython` step converts any legacy `"moderator"` role to `"admin"`, deletes any `"Best Doctor moderator"` group, and backfills `PatientProfile` for existing `"patient"` users.
- **Data Safety:** Applied non-destructively to PostgreSQL 18.4; zero existing records deleted.

---

## 6. Verification & Test Results

- **Django System Check:** `python manage.py check` — `System check identified no issues (0 silenced).`
- **Live PostgreSQL Registration, Login & RBAC Verification (`verify_pg_module03.py`):**
  - **TEST 1 (New Patient Registration):** `PASSED` — Registered via `/accounts/register/patient/`, `User` (`role="patient"`) and `PatientProfile` created in PostgreSQL, Free membership default verified.
  - **TEST 2 (New Patient Login):** `PASSED` — Activated, logged in via username & email, redirected to `/dashboard/`, blocked from `/dashboard/chambers/` (`403`) and `/operations/` (`302`), logged out.
  - **TEST 3 (New Doctor Registration):** `PASSED` — Registered via `/accounts/register/doctor/`, `User` (`role="doctor"`) and pending `Doctor` profile (`status="pending"`, `verified=False`) created in PostgreSQL.
  - **TEST 4 (New Doctor Login):** `PASSED` — Activated, logged in via username & email, redirected to `/dashboard/`, blocked from `/operations/` (`302`), logged out.
  - **TEST 5 (Auth Security):** `PASSED` — Incorrect password, duplicate email, and unauthorized access rejected properly.
- **Automated Test Suite (`LOCAL_SQLITE=1 python manage.py test tests`):** Verified `test_platform.py`, `test_migration.py`, `test_concurrency.py`, `test_auth_repair.py`, and `test_rbac_module03.py` (see completion report for exact counts).
- **Browser-based Testing:** Real interactive browser UI testing was not executed in this environment (`NOT TESTED` in a live browser; HTTP flows were verified end-to-end via Django's `Client` against PostgreSQL).
