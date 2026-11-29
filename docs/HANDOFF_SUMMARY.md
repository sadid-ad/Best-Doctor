# BEST DOCTORS — Project State & Handoff Prompt

Paste the section below into a new AI coding session if you ever want to continue from this exact checkpoint in another account.

---

## Project Context for Next Session

We are working on **BEST DOCTORS** (a Django 5.2 + DRF + PostgreSQL/SQLite healthcare & doctor directory platform) in workspace `c:\Users\shadi\OneDrive\Desktop\Best Doctor - -`.

### What Has Already Been Completed & Verified
1. **Patient-Only Premium Subscription Logic**:
   - `billing/patients.py`: `active_subscription(user)`, `is_premium_patient(user)`, `patient_tier(user)`, `features(user)`, `submit_receipt`, `reconcile_patient`, `initiate_gateway`, `gateway_callback`.
   - `publishing/context.py`: Injects `patient_tier` (`"free"` or `"premium"`), `active_membership`, and `patient_rights` into all templates.
   - `directory/chambers.py`, `directory/search.py`, `directory/forms.py`: Removed doctor `chamber_limit`, removed doctor `paid_featured` ranking, and made `requested_plan` hidden/optional (`"basic"`). Doctors register and manage unlimited chambers for free.
2. **Unified Registration & Split-Screen Auth UI**:
   - `accounts/models.py` + `accounts/migrations/0004_gender_field.py`: Added `gender` field on `User`.
   - `accounts/views.py` + `config/urls.py`: `patient_signup` (`/accounts/register/patient/`), `signup` (`/accounts/signup/`), `doctor-login` (`/accounts/login/doctor/`), `activate`, `resend_activation`, `profile`.
   - `templates/base.html`: Unified **Join BEST DOCTORS** dropdown (Patient / Doctor), brand wordmark, and Free/Premium nav badge.
   - Split-screen auth templates: `templates/registration/login.html`, `templates/registration/doctor_login.html`, `templates/registration/patient_signup.html`, `templates/directory/apply.html`, `templates/registration/password_reset_form.html`, `templates/registration/password_reset_confirm.html`.
3. **BEST DOCTORS Brand Identity & Design System**:
   - `static/site.css` (design tokens, Free vs `theme-premium`, cards, profiles, dashboards, responsive layout).
   - `static/images/favicon.svg`, `static/images/brand/logo-light.svg`, `static/images/brand/logo-dark.svg`.
4. **Disease & Symptom Search + Autocomplete**:
   - `directory/conditions.py`: Multi-symptom tokenization (e.g. `"Fever, cold and cough"`), urgent symptom emergency warnings, rating/experience/fee sorting, and `/api/v1/search/suggest/` JSON endpoint.
   - `static/site.js`: Live datalist autocomplete for `.hero-search input[name="q"]` and `#condition-input`.
   - `directory/management/commands/seed_medical_search.py`: Seeds 15 core symptoms/diseases mapped to specialties.
5. **Upgraded Core Pages**:
   - `templates/directory/home.html`, `templates/directory/card.html`, `templates/directory/detail.html`, `templates/directory/conditions.html`, `templates/patient-plans.html`, `templates/dashboard.html`, `directory/templatetags/directory_tags.py` (`split`, `strip`, `weekday`, `structured_data`).
6. **Verified Test & Check Status**:
   - `LOCAL_SQLITE=1 .\.venv-local\Scripts\python.exe manage.py migrate` -> applied cleanly.
   - `LOCAL_SQLITE=1 .\.venv-local\Scripts\python.exe manage.py test tests` -> 37 tests ran, 36 passed, 1 skipped (PostgreSQL-only concurrency test).

### How to Run Locally (PowerShell)
```powershell
.\start.ps1 -LocalSQLite
```
Or run tests:
```powershell
$env:LOCAL_SQLITE='1'; .\.venv-local\Scripts\python.exe manage.py test tests
```
