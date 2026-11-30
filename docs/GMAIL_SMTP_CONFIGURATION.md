# BEST DOCTORS — Gmail SMTP & `.env` Configuration

**Date:** 2026-12-01  
**Scope:** `.env` environment configuration, `config/settings.py` Gmail SMTP integration, Git security, `test_email` management command, and Patient/Doctor email activation verification.

---

## 1. `.env` Configuration
All existing database and secret variables in `.env` were preserved, and the Gmail SMTP variables were added:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=shadidaldeen@gmail.com
EMAIL_HOST_PASSWORD=<16-char-gmail-app-password>
DEFAULT_FROM_EMAIL=shadidaldeen@gmail.com
```

### Git Security
- `.env` is listed in `.gitignore` and must never be committed.
- `.env.example` contains only variable names and safe placeholders—no real passwords or secrets.
- `accounts/management/commands/test_email.py` logs only boolean flags (`EMAIL_HOST_PASSWORD configured: True/False`) and never prints credentials.

---

## 2. `config/settings.py` Changes
Updated `config/settings.py` to read all email settings from `.env`:
- `EMAIL_BACKEND`: Reads `EMAIL_BACKEND` from `.env` (defaults to `console.EmailBackend` in `DEBUG`, `smtp.EmailBackend` in production).
- `EMAIL_HOST`: Defaults to `smtp.gmail.com`.
- `EMAIL_PORT`: Integer from `EMAIL_PORT` (default `587`).
- `EMAIL_USE_TLS`: Parsed as a boolean (`"1"`, `"true"`, `"yes"`).
- `EMAIL_HOST_USER` & `EMAIL_HOST_PASSWORD`: Read from `.env`.
- `DEFAULT_FROM_EMAIL`: Uses `DEFAULT_FROM_EMAIL` if non-empty, falling back to `EMAIL_HOST_USER` or `webmaster@localhost`.
- `EMAIL_TIMEOUT`: `15` seconds by default (`EMAIL_TIMEOUT` env var).
- `PASSWORD_RESET_TIMEOUT`: `86400` seconds (24 hours) by default (`ACTIVATION_TOKEN_TIMEOUT` env var).

---

## 3. Gmail App Password Setup
1. Enable **2-Step Verification** on your Google Account.
2. Go to **Google Account → Security → App passwords**.
3. Generate a **16-character App Password** for **Mail**.
4. Put that 16-character App Password (without spaces) into `EMAIL_HOST_PASSWORD` in `.env` (do not use your regular Gmail login password).
5. Restart the Django server after updating `.env`.

---

## 4. Testing Email Delivery
Use the new management command:
```powershell
.\.venv-local\Scripts\python.exe manage.py test_email
# Or specify a custom recipient:
.\.venv-local\Scripts\python.exe manage.py test_email --to your@email.com
```

---

## 5. Patient & Doctor Activation Workflows
- **Patient Registration (`/accounts/register/patient/`):** Creates `User` (`role="patient"`, `is_active=False`, `awaiting_activation=True`, `email_verified=False`) and `PatientProfile`, sends activation email via `send_activation(user)`, activates on `/accounts/activate/<pk>/<token>/` (`email_verified=True`, `is_active=True`), and redirects to `/accounts/login/`. Resend available at `/accounts/resend/`.
- **Doctor Registration (`/accounts/register/doctor/`):** Creates `User` (`role="doctor"`, `is_active=False`, `awaiting_activation=True`, `email_verified=False`) and `Doctor` (`status="pending"`, `verified=False`), sends activation email, activates user account on token click (preserving `Doctor.status="pending"` until Admin approval), and redirects to `/accounts/login/doctor/`.
- **SMS Note:** Phone OTP (`accounts/verification.py`) remains separate from Gmail SMTP and requires `SMS_GATEWAY_URL` and `SMS_API_KEY` in `.env` (currently **NOT CONFIGURED**).

---

## 6. Actual Test Results
- **`python manage.py check`:** `System check identified no issues (0 silenced).`
- **Live SMTP Test (`python manage.py test_email`):** **FAILED** with `SMTPServerDisconnected: Connection unexpectedly closed` against `smtp.gmail.com:587` (with the current placeholder/unaccepted password or local firewall/port-587 restriction; replace `EMAIL_HOST_PASSWORD` in `.env` with a valid 16-character Gmail App Password and re-run `python manage.py test_email`).
- **Automated Test Suite (`LOCAL_SQLITE=1 python manage.py test tests`):** Covers Patient & Doctor registration, activation email generation, token activation, resend activation, and login.
