from datetime import timedelta
import secrets

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from care.channels import SMSClient
from directory.contact import phone_digits
from .models import PhoneOTP


def normalize_phone(raw_phone: str) -> str:
    """Normalize local Bangladesh (01XXXXXXXXX) or international numbers to +<digits>."""
    digits = phone_digits((raw_phone or "").strip())
    return f"+{digits}"


def send_phone_otp(user, raw_phone: str) -> tuple[bool, str]:
    """Generate a hashed 6-digit OTP and send via configured SMSClient."""
    try:
        phone = normalize_phone(raw_phone)
    except ValidationError as exc:
        return False, " ".join(exc.messages)

    sms = SMSClient()
    if not sms.is_configured():
        return (
            False,
            "SMS gateway is NOT CONFIGURED. Set SMS_GATEWAY_URL and SMS_API_KEY in .env.",
        )

    cooldown_since = timezone.now() - timedelta(
        seconds=PhoneOTP.RESEND_COOLDOWN_SECONDS
    )
    if PhoneOTP.objects.filter(user=user, created_at__gte=cooldown_since).exists():
        return (
            False,
            f"Please wait {PhoneOTP.RESEND_COOLDOWN_SECONDS} seconds before requesting another OTP.",
        )

    code = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = timezone.now() + timedelta(seconds=PhoneOTP.OTP_TTL_SECONDS)

    with transaction.atomic():
        PhoneOTP.objects.filter(user=user, consumed=False).update(consumed=True)
        otp = PhoneOTP.objects.create(
            user=user,
            phone=phone,
            code_hash=make_password(code),
            expires_at=expires_at,
        )

    result = sms.send_sms(
        phone,
        f"Your BEST DOCTORS verification code is {code}. Valid for 5 minutes.",
    )
    if not result.sent:
        otp.consumed = True
        otp.save(update_fields=["consumed"])
        return False, result.reason or "SMS delivery failed."

    return True, f"Verification code sent to {phone}."


def verify_phone_otp(user, raw_phone: str, code: str) -> tuple[bool, str]:
    """Validate an OTP against expiry, attempt limits, and hashed code."""
    try:
        phone = normalize_phone(raw_phone)
    except ValidationError as exc:
        return False, " ".join(exc.messages)

    with transaction.atomic():
        otp = (
            PhoneOTP.objects.select_for_update()
            .filter(user=user, phone=phone, consumed=False)
            .order_by("-created_at")
            .first()
        )
        if otp is None:
            return False, "No active verification code found. Please request a new OTP."
        if otp.is_expired:
            otp.consumed = True
            otp.save(update_fields=["consumed"])
            return False, "Verification code has expired. Please request a new OTP."
        if otp.is_locked:
            otp.consumed = True
            otp.save(update_fields=["consumed"])
            return False, "Maximum OTP attempts exceeded. Please request a new OTP."

        if not check_password((code or "").strip(), otp.code_hash):
            otp.attempts += 1
            if otp.attempts >= PhoneOTP.MAX_ATTEMPTS:
                otp.consumed = True
                otp.save(update_fields=["attempts", "consumed"])
                return False, "Maximum OTP attempts exceeded. Please request a new OTP."
            otp.save(update_fields=["attempts"])
            remaining = PhoneOTP.MAX_ATTEMPTS - otp.attempts
            return False, f"Invalid verification code. {remaining} attempt(s) remaining."

        otp.consumed = True
        otp.save(update_fields=["consumed"])
        user.phone = phone
        user.phone_verified = True
        user.save(update_fields=["phone", "phone_verified"])
        return True, "Phone number verified successfully."
