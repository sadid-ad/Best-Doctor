# BEST DOCTORS — Email & Phone Verification Repair

**Completion Date:** 2026-12-01  
**Scope:** Gmail SMTP configuration, Patient & Doctor email activation tracking (`email_verified`), resend activation rate limiting, Bangladesh (`+880`) Phone OTP verification (`PhoneOTP`, `accounts/verification.py`), Admin visibility/actions, and verification tests.

---

## 1. Root Cause Summary
1. **No SMTP Defaults / Rigid TLS Config:** `config/settings.py` defaulted `EMAIL_HOST` to `"localhost"` instead of `smtp.gmail.com` and hardcoded `EMAIL_USE_TLS = True` without reading `EMAIL_USE_TLS` or `EMAIL_TIMEOUT` from `.env`.
2. **No Explicit Verification Flags on `User`:** `accounts.User` tracked `is_active` and `awaiting_activation`, but lacked `email_verified` and `phone_verified` booleans for Admin visibility and post-activation state.
3. **No Phone OTP Verification Flow:** While `care/channels.py` provided `SMSClient` and `directory/contact.py` provided `phone_digits`, there was no `PhoneOTP` model, hashed OTP storage, expiry/attempt-limit/cooldown enforcement, or `/accounts/phone/verify/` UI.

---

## 2. Configuration Instructions & Environment Variables

### 2.1 Required `.env` Variables (Never commit `.env` to Git)
`.gitignore` excludes `.env`. Configure `.env` using `.env.example`:

```dotenv
# Development (prints activation & reset links to terminal)
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend

# Production (Gmail SMTP)
# EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-address@gmail.com
EMAIL_HOST_PASSWORD=your-16-char-gmail-app-password
DEFAULT_FROM_EMAIL=Best Doctors <your-address@gmail.com>
ACTIVATION_TOKEN_TIMEOUT=86400

# Optional SMS OTP Gateway (leave blank until provider is configured)
SMS_GATEWAY_URL=
SMS_API_KEY=
SMS_SENDER_ID=BestDoctor
```

### 2.2 Gmail App Password Setup
1. Enable **2-Step Verification** on the Google Account used for sending emails.
2. Open Google Account → **Security** → **App passwords**.
3. Create a new App Password for **Mail** / **Other (Best Doctors)**.
4. Copy the 16-character App Password into `EMAIL_HOST_PASSWORD` in `.env` (never use your normal Gmail login password, and never hardcode it in source files).
5. Set `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` when ready for live SMTP delivery.

### 2.3 SMS Provider Setup Requirements
- `care/channels.py:SMSClient` sends JSON POST requests (`sender_id`, `to`, `message`) with `Authorization: Bearer <SMS_API_KEY>` to `SMS_GATEWAY_URL`.
- Until `SMS_GATEWAY_URL` and `SMS_API_KEY` are configured in `.env`, `/accounts/phone/verify/` clearly displays **SMS Gateway NOT CONFIGURED** and refuses to fake SMS delivery or mark phones verified.

---

## 3. Activation & OTP Workflows

### 3.1 Patient & Doctor Email Activation
1. Patient (`/accounts/register/patient/`) or Doctor (`/accounts/register/doctor/`) registers → `User` is created with `is_active=False`, `awaiting_activation=True`, `email_verified=False` (and for Doctors, `Doctor.status="pending"`, `verified=False`).
2. `send_activation(user)` generates a time-limited token (`default_token_generator`, controlled by `PASSWORD_RESET_TIMEOUT` = 86400s) and sends the activation link without `fail_silently=True`.
3. Opening `/accounts/activate/<pk>/<token>/` validates the token, sets `is_active=True`, `awaiting_activation=False`, `email_verified=True`, and redirects to `/accounts/login/` (Patient) or `/accounts/login/doctor/` (Doctor).
4. **Resend Activation (`/accounts/resend/`):** Rate-limited by `FormRateLimit`, validates email format, and shows a generic info message without revealing whether an arbitrary email exists.

### 3.2 Phone Number OTP Verification (`/accounts/phone/verify/`)
- Normalizes Bangladesh (`01XXXXXXXXX` → `+8801XXXXXXXXX`) and international numbers via `accounts/verification.py:normalize_phone()`.
- Generates a 6-digit OTP (`secrets.randbelow`), stores only its salted hash (`make_password`) in `accounts.PhoneOTP`, expires in **5 minutes** (`300s`), enforces a **60-second** resend cooldown, and locks after **5** failed attempts.

---

## 4. Test Results & Remaining Issues
- **Automated Test Suite (`LOCAL_SQLITE=1 python manage.py test tests`):** Covers `test_verification.py`, `test_auth_repair.py`, `test_rbac_module03.py`, `test_platform.py`, `test_migration.py`, and `test_concurrency.py`.
- **Live Gmail SMTP & Live SMS Gateway:** **NOT CONFIGURED** in local `.env` (no live Gmail App Password or SMS provider API key present in `.env`; development uses `console.EmailBackend` and SMS shows `NOT CONFIGURED`).
