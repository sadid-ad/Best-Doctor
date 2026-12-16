# Best Doctor Bangladesh

A server-rendered Django and PostgreSQL rebuild of bestdoctor.com.bd. The directory supports Bengali content, moderated listings, hospital and specialty discovery, chamber schedules and appointment requests. The implementation and outstanding parity work are tracked in [docs/PROGRESS.md](docs/PROGRESS.md).

## Portable Setup (Fresh Install / Project Transfer)

When transferring this project (e.g., via ZIP) to another machine:

1. **Install dependencies** (includes `argon2-cffi` for Argon2 password hashing):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Configure environment variables**:
   - Copy `.env.example` to `.env` (or set `LOCAL_SQLITE=1` for standalone SQLite).
   - Optionally override `ADMIN_EMAIL`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD` in `.env` before initialization.
3. **Initialize the database** (automatically seeds Bangladesh directory data, sample doctors, and the initial admin account without overwriting existing records or resetting existing admin passwords):
   ```powershell
   python manage.py migrate
   ```
   You can also re-run the idempotent seed commands safely at any time:
   ```powershell
   python manage.py seed_sample_doctors
   python manage.py ensure_admin
   ```
4. **Run the server**:
   ```powershell
   .\start.ps1 -LocalSQLite   # Windows SQLite quick-start
   # or:
   python manage.py runserver 127.0.0.1:8000
   ```

## Local setup on Windows

In this workspace run `.\start.ps1 -LocalSQLite` in PowerShell to launch the independently migrated development database at http://127.0.0.1:8000/. The script selects .venv-local when available. The copied .pgdata was initialized with PostgreSQL 19. The PostgreSQL 18 executable on this machine cannot open it. Use a matching PostgreSQL 19 server and a verified backup for that cluster. Running without the switch uses the configured PostgreSQL connection.

Install Python 3.13 and PostgreSQL. Create an application database and a database login that owns it. Copy .env.example to .env and configure its PG variables and secret. The current checkout has an isolated development database on 127.0.0.1 port 55439, with credentials in its local .env. Keep .env and .pgdata private.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Visit http://127.0.0.1:8000/. Django admin is at /admin/, the signed-in dashboard is at /dashboard/, and operational management is at /operations/. An administrator can grant granular model permissions to staff through Django groups. Superusers have all permissions. The role field describes a user's directory role. Staff status and Django permissions govern privileged actions.

To restart the isolated development PostgreSQL instance after reboot, from this workspace run:

```powershell
& 'C:\Program Files\PostgreSQL\19\bin\pg_ctl.exe' -D .pgdata -l .pglog -o '-p 55439 -h 127.0.0.1' start
```

## Local data and testing

On an empty development directory, `python manage.py load_reference_demo` loads six screenshot-derived listings and the source artwork. The command refuses to run against a populated directory or with production settings. Blank credentials, review scores and verification badges are never inferred. Console email in development prints activation, reset and newsletter links to the local terminal.

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests
python manage.py spectacular --validate --file schema.yml
```

The PostgreSQL test user needs CREATEDB for Django's separate test database. A disposable SQLite smoke environment is available with DEBUG enabled and LOCAL_SQLITE=1. PostgreSQL is the default.

## API

Browse /api/v1/ for public and authenticated resources. Interactive OpenAPI documentation is at /api/docs/ and the schema is at /api/schema/. Private endpoints support signed-in sessions and DRF tokens. Create an authorized token via Django admin or `python manage.py drf_create_token USERNAME`. Send `Authorization: Token <token>` over HTTPS. The doctor list accepts the same query parameters as the HTML directory. Appointments start pending and require a chamber decision.

## Migration and deployment

See [migration instructions](docs/MIGRATION.md), [deployment instructions](docs/DEPLOYMENT.md), [website audit](docs/WEBSITE_AUDIT.md) and [implementation status](docs/PROGRESS.md). The project contains no production merchant configuration.


## Patient and doctor workflows

Visit /diseases/ for bilingual symptom and specialist search, /plans/ for patient plans and receipts, /dashboard/ for appointments and /operations/reports/ for date-filtered operations totals. Staff publish patient prices, durations and merchant payment instructions under Operations → Patient plans. Free access is automatic. Doctor listing plans are managed separately through /shop/.

After reviewing the merchant statement, staff open Operations → Patient payments, enter the verified BDT amount and confirm the decision. A receipt, reference or client-side status cannot grant access. A renewal follows the last unexpired settled term. Mark a refund only after the provider has refunded the patient. Each decision is recorded. Disabling a plan stops new orders and existing paid terms continue to expiry.

### Doctor profile checkout

Apply the Django migrations and set the `WOO_*` variables in `.env.example`. Use a WooCommerce REST API key with read and write access, and create virtual products for Standard and Pro. Their checkout totals must match the Django USD quotes. Set `WOO_DOCTOR_PAYMENT_METHODS` to the IDs of online gateways that report a settled transaction ID and payment date. In WooCommerce, create an active **Order updated** webhook pointing to `/payments/woocommerce/webhook/` on the public Django HTTPS origin and use the same webhook secret.

Use a persistent, non-public `PRIVATE_UPLOAD_ROOT` for profile drafts and certificates. Admin can open the submitted profile and its attachments from the review queue. The paid profile enters that queue after payment confirmation. The subscription starts after Admin approval.

### Appointment checkout

Set `WOO_APPOINTMENT_PRODUCT_ID` to a WooCommerce virtual product that can be paid in BDT using the configured online gateway. The Django consultation fee sets the order total. Reuse the **Order updated** webhook above. A positive-fee booking holds the time for up to 15 minutes. The webhook confirms the booking only after checking the WooCommerce order and exact amount. Admin can review late or cancelled payments under Operations → Payments and issue refunds in WooCommerce.

### Notifications

Apply the Django migrations before using the notification inbox. Run `python manage.py notify_patients` from a scheduled worker using the same database and provider environment as the web app. Run it every few minutes for timely delivery. Each run queues appointment reminders within 24 hours, subscription reminders within seven days, and expiration notices, including doctor terms that ended in the past seven days. It processes up to 200 queued external deliveries. The website inbox updates immediately. Admin → Notifications shows recipient preferences, English and Bangla templates, and each channel's delivery state. “Sent” means the provider accepted the message. An interrupted delivery with no provider acknowledgment is marked “Unknown” for review. The Render blueprint does not provision a scheduled worker.

Configure the existing SMTP, SMS and WhatsApp variables in `.env.example`. For general WhatsApp notifications outside an open conversation, configure approved English and Bangla utility templates with one body text parameter via `WHATSAPP_NOTIFICATION_TEMPLATE_EN` and `WHATSAPP_NOTIFICATION_TEMPLATE_BN`. SMS and general WhatsApp delivery require a verified account phone.

### Doctor booking alerts

Run `python manage.py migrate care` before restarting the web app and scheduled worker. Keep both on the same database, Django secret and environment. Pause old workers during rollout. Check existing queued doctor notifications before enabling the provider. Jobs created before this migration retain their original routing.

The initial booking alert uses only the linked doctor's profile WhatsApp number. The doctor must confirm that number and opt in at `/notifications/preferences/` after any profile change to the number. Verify ownership operationally before enabling alerts. A public contact link or phone verification alone does not grant consent. The doctor may withdraw consent on the same page. Missing owners have no doctor inbox or delivery job.

Create a Meta utility template named `doctor_appointment_alert` with translations `bn` and `en`. Both versions require a **static** website button linking to the site's HTTPS `/dashboard/` route, which requires authentication. Never add a patient ID, guest link, access key or patient name. Submit both versions for approval. Suggested body text follows.

```text
BEST DOCTORS
সম্মানিত {{1}},
আপনার কাছে একটি নতুন অ্যাপয়েন্টমেন্টের অনুরোধ এসেছে।
অ্যাপয়েন্টমেন্ট আইডি {{2}}
তারিখ {{3}}
সময় {{4}} (বাংলাদেশ সময়)
চেম্বার {{5}}
বিস্তারিত ও বর্তমান অবস্থা দেখতে ড্যাশবোর্ডে লগইন করুন।
ধন্যবাদ, BEST DOCTORS
```

```text
BEST DOCTORS
Dear {{1}},
You have a new appointment request.
Appointment ID {{2}}
Date {{3}}
Time {{4}} (Bangladesh time)
Chamber {{5}}
Sign in to your dashboard for the details and current status.
Thank you, BEST DOCTORS
```

Set `WHATSAPP_TEMPLATE_NAME`, `WHATSAPP_PHONE_NUMBER_ID`, a supported `WHATSAPP_API_VERSION` in vNN.0 format, and `WHATSAPP_ACCESS_TOKEN` (falls back to the existing `WHATSAPP_API_TOKEN`). Configure `WHATSAPP_APP_SECRET` and a separate random `WHATSAPP_WEBHOOK_VERIFY_TOKEN`. Subscribe to messages at `https://YOUR-DOMAIN/webhooks/whatsapp/`. Redact query strings, Authorization headers and webhook bodies from logs. Set `WHATSAPP_ENABLED=true` for this channel only when ready. Schedule `python manage.py notify_patients` every minute. This command also processes all existing reminders and external notification queues.

The worker reads committed jobs. Pending paid reservations and immediately confirmed free appointments each generate one initial job. A provider ID indicates submission. Signed status events establish sent, delivered, read or failed states. Check the operations inbox. HTTP 429, server errors and refused connections have up to two retries after one and five minutes. Review unknown outcomes with the provider before considering any resend. Skipped jobs are not automatically backfilled.

Configure CANCELLATION_HOURS for the patient cancellation deadline. /api/docs/ shows the versioned API and /api/v1/auth/token/ accepts credentials over HTTPS. The local repository has no live card checkout or merchant secrets.
