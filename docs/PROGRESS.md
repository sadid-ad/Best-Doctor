# Migration checkpoint

## Running application

The workspace contains a Django 5.2 application with PostgreSQL, Django templates, Bootstrap, DRF, migrations, local assets and a populated development directory. The public website is still served by WordPress. Production deployment is a separate operation.

The initial local directory contains six clearly labelled reference profiles from the supplied screenshots. Source imports use the original WordPress slugs. Newly imported doctors enter the moderation queue. A published reference fixture and a pending source record may therefore describe the same doctor in this development database. Production should start with an empty database and the reviewed source import.

## Source inventory

The public WordPress REST snapshot contains nine doctors, sixteen pages, eighteen specialty terms, twenty hospital terms, twenty-nine location terms, four designation terms and fourteen tags. The public posts endpoint returned zero posts. The migration/source directory contains the UTF-8 snapshot and ten media files. Available public metadata does not establish clinical verification, paid entitlements, authenticated account ownership, appointments or private documents.

## Implemented workflows

- Bengali and English search, compound filters, grid/list results, doctor detail, specialty/hospital pages and dependent locations.
- Approval-based applications, private verification documents, ownership claims, pending profile edits and chamber schedules.
- Email activation, sign-in, password reset/change, patient favorites, appointment requests and moderation. Appointment transitions enforce owner or patient access and active slots have a database uniqueness constraint.
- Doctor and staff dashboards, editorial and directory administration, review moderation, contact and newsletter forms.
- Time-limited plan records, chamber limits and renewal requests. Live payment acceptance requires merchant configuration.
- Versioned APIs, schema, sitemaps, structured data and import commands for WXR, CSV, local media and public WordPress snapshots.

## Before production cutover

The local PostgreSQL import has been checked by database query. It contains nine pending source doctors with nine portraits, ten chambers, forty-seven schedule rows and sixteen draft pages. The six published development fixtures remain separately identifiable. The local workflow suite now covers fourteen tests, including paid entitlement expiry, optional signup within registration, moderated profile edits, ownership permissions and reserved-slot removal.

Staff can now edit header and footer navigation in Operations. Bengali FAQ entries cover directory search, booking status and profile corrections. Doctors can propose changes to their portrait, specialty, consultation types, experience and fees. Accepted changes merge with the current profile. The booking form loads available half-hour start times for the selected date and chamber.

1. Reconcile imported doctor details, chamber schedules and source URLs in staging. Review the demo medical text and placeholder telephone numbers on original editorial pages before publication.
2. Obtain any private plugin export needed to migrate accounts, verified evidence, billing history and appointments. Agree on account activation and consent for historical records.
3. Complete feature parity for plan entitlements, payment reconciliation, profile editing and any remaining differences identified in browser QA and the website audit.
4. Configure SMTP, shared-cache rate limiting, media storage, domain, HTTPS and backups. Test the real email and merchant systems separately. Perform a migration rehearsal and authorize cutover.

## Patient platform audit, 27 November 2026

The existing billing tables describe doctor listings. Booking accepts any signed-in account. Reviews have no consultation foreign key. The directory has specialties and keyword filters but no curated disease–symptom relationships. The supplied virtual environment refers to another computer. Preserve doctor billing, imported content and private evidence. Implement patient receipts and entitlements first, then calendar and review enforcement across forms and DRF, managed search, UI, migration rehearsal and regression tests.

## Completion update, 28 November 2026

- Added configurable payment gateway adapters (`billing/gateways.py`) for SSLCommerz, bKash, Nagad, and Stripe with server-side callback verification endpoints (`/payments/initiate/`, `/payments/callback/<provider>/`).
- Added configurable WhatsApp Business Cloud API and SMS notification adapters (`care/channels.py`) wired into `care/notifications.py`.
- Extended DRF API (`/api/v1/auth/me/`, `/api/v1/auth/register/`, `/api/v1/chambers/<id>/slots/`, doctor `average_rating` and `review_count`).
- Upgraded patient, doctor, and staff dashboards (`templates/dashboard.html`, `config/dashboard.py`, `config/operations.py`) with membership status, payment history, pending payment review queue, doctor leave link, and additional operations resources.

## Master Upgrade — BEST DOCTORS (29 November 2026)

- **Patient-Only Premium Business Logic**: Removed doctor `chamber_limit` in `directory/chambers.py`, removed `paid_featured` doctor ranking in `directory/search.py`, and hid `requested_plan` from doctor registration (`directory/forms.py`). Doctors register and manage unlimited chambers for free. Added `active_subscription`, `is_premium_patient`, and `patient_tier` in `billing/patients.py` and exposed them globally via `publishing/context.py`.
- **Unified Registration & Auth UX**: Added `gender` to `accounts/models.py` (`accounts/migrations/0004_gender_field.py`), created `PatientSignupForm` and `patient_signup` (`/accounts/register/patient/`) and dedicated Doctor Login (`/accounts/login/doctor/`). Redesigned login, patient registration, doctor registration, and password reset templates with split-screen medical UI, password visibility toggles, and unified `Join BEST DOCTORS` navigation in `templates/base.html`.
- **BEST DOCTORS Brand Identity**: Created SVG brand assets (`static/images/favicon.svg`, `static/images/brand/logo-light.svg`, `static/images/brand/logo-dark.svg`) and a unified CSS design system in `static/site.css`.
- **Disease & Symptom Search Engine**: Upgraded `directory/conditions.py` with multi-symptom tokenization, urgent emergency warning detection, rating/experience/fee sorting, and `/api/v1/search/suggest/` autocomplete wired into `static/site.js`. Added `seed_medical_search` management command.
- **Free vs Premium Patient & Doctor Profiles**: Upgraded `templates/directory/home.html`, `templates/directory/card.html`, `templates/directory/detail.html`, `templates/directory/conditions.html`, `templates/patient-plans.html`, and `templates/dashboard.html` with distinct Free (`badge-free`) and Premium (`theme-premium`, `premium-badge`, `membership-premium`) themes.
- **Verification**: Applied `accounts.0004_gender_field`, verified `makemigrations --check --dry-run` (no pending changes), `manage.py check` (0 issues), and `manage.py test tests` (37 tests ran, 36 passed, 1 PostgreSQL-only concurrency test skipped under `LOCAL_SQLITE=1`).
