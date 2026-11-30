from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import PhoneOTP, User
from accounts.verification import normalize_phone, send_phone_otp, verify_phone_otp
from care.channels import ChannelResult
from directory.models import Specialty


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EmailAndPhoneVerificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spec, _ = Specialty.objects.get_or_create(
            slug="medicine",
            defaults={"name": "Medicine", "name_bn": "মেডিসিন"},
        )

    def test_invalid_and_expired_activation_tokens_and_resend(self):
        user = User.objects.create_user(
            "token_tester",
            "tokentester@example.invalid",
            "VerifyPass-2026!",
            role="patient",
            is_active=False,
            awaiting_activation=True,
        )

        # Invalid token -> 400
        bad_res = self.client.get(reverse("activate", args=[user.pk, "invalid-token"]))
        self.assertEqual(bad_res.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

        # Expired token -> 400
        token = default_token_generator.make_token(user)
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            exp_res = self.client.get(reverse("activate", args=[user.pk, token]))
            self.assertEqual(exp_res.status_code, 400)

        # Resend activation for pending account
        resend_ok = self.client.post(
            "/accounts/resend/", {"email": "tokentester@example.invalid"}
        )
        self.assertRedirects(resend_ok, "/accounts/login/")
        self.assertEqual(len(mail.outbox), 1)

        # Resend for unknown email does not leak existence
        resend_unknown = self.client.post(
            "/accounts/resend/", {"email": "nonexistent@example.invalid"}
        )
        self.assertRedirects(resend_unknown, "/accounts/login/")
        self.assertEqual(len(mail.outbox), 1)

    def test_phone_normalization_and_unconfigured_sms_refused(self):
        self.assertEqual(normalize_phone("01711-000000"), "+8801711000000")
        user = User.objects.create_user(
            "sms_user", "sms_user@example.invalid", "VerifyPass-2026!", phone="01711000000"
        )
        ok, msg = send_phone_otp(user, "01711000000")
        self.assertFalse(ok)
        self.assertIn("NOT CONFIGURED", msg)
        user.refresh_from_db()
        self.assertFalse(user.phone_verified)

    def test_phone_otp_success_cooldown_incorrect_and_expired(self):
        user = User.objects.create_user(
            "otp_user", "otp_user@example.invalid", "VerifyPass-2026!", phone="01711000000"
        )
        sent_messages = []

        def fake_send_sms(self_client, to_phone, body):
            sent_messages.append((to_phone, body))
            return ChannelResult(sent=True, provider="sms")

        with patch("care.channels.SMSClient.is_configured", return_value=True), patch(
            "care.channels.SMSClient.send_sms", new=fake_send_sms
        ):
            ok, _ = send_phone_otp(user, "01711000000")
            self.assertTrue(ok)
            self.assertEqual(len(sent_messages), 1)
            self.assertEqual(sent_messages[0][0], "8801711000000" if False else "+8801711000000")

            # Cooldown blocks immediate resend
            ok_cd, msg_cd = send_phone_otp(user, "01711000000")
            self.assertFalse(ok_cd)
            self.assertIn("wait", msg_cd.lower())

            # Incorrect OTP
            ok_bad, msg_bad = verify_phone_otp(user, "01711000000", "000000")
            self.assertFalse(ok_bad)
            self.assertIn("remaining", msg_bad.lower())

            # Extract real 6-digit OTP from sent message and verify
            code = [w for w in sent_messages[0][1].replace(".", "").split() if w.isdigit() and len(w) == 6][0]
            ok_good, _ = verify_phone_otp(user, "01711000000", code)
            self.assertTrue(ok_good)
            user.refresh_from_db()
            self.assertTrue(user.phone_verified)
            self.assertEqual(user.phone, "+8801711000000")

            # Expired OTP test
            PhoneOTP.objects.filter(user=user).delete()
            ok2, _ = send_phone_otp(user, "01711000000")
            self.assertTrue(ok2)
            PhoneOTP.objects.filter(user=user, consumed=False).update(
                expires_at=timezone.now() - timedelta(minutes=1)
            )
            code2 = [w for w in sent_messages[1][1].replace(".", "").split() if w.isdigit() and len(w) == 6][0]
            ok_exp, msg_exp = verify_phone_otp(user, "01711000000", code2)
            self.assertFalse(ok_exp)
            self.assertIn("expired", msg_exp.lower())
