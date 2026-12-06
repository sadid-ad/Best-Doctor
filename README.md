# Best Doctor Bangladesh

A server-rendered Django and PostgreSQL rebuild of bestdoctor.com.bd. The directory supports Bengali content, moderated listings, hospital and specialty discovery, chamber schedules and appointment requests. The implementation and outstanding parity work are tracked in [docs/PROGRESS.md](docs/PROGRESS.md).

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

Configure the existing SMTP, SMS and WhatsApp variables in `.env.example`. For WhatsApp notifications outside an open conversation, configure approved English and Bangla utility templates with one body text parameter via `WHATSAPP_NOTIFICATION_TEMPLATE_EN` and `WHATSAPP_NOTIFICATION_TEMPLATE_BN`. SMS and WhatsApp delivery require a verified phone number.

Configure CANCELLATION_HOURS for the patient cancellation deadline. /api/docs/ shows the versioned API and /api/v1/auth/token/ accepts credentials over HTTPS. The local repository has no live card checkout or merchant secrets.
