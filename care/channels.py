"""External messaging channel adapters (WhatsApp Business API & SMS).

Click-to-chat (wa.me) links in directory/contact.py only open a pre-filled
draft in the visitor's WhatsApp client. Automated server-side delivery requires
configured provider credentials via environment variables.
"""

from dataclasses import dataclass
import json
import os
from urllib import request as urlrequest
from urllib.error import URLError

from django.core.exceptions import ValidationError
from directory.contact import phone_digits


@dataclass
class ChannelResult:
    sent: bool
    provider: str
    reason: str = ""


class WhatsAppBusinessClient:
    """Adapter for Meta's official WhatsApp Business Cloud API."""

    def __init__(self):
        self.token = os.getenv("WHATSAPP_API_TOKEN", "")
        self.phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
        self.api_version = os.getenv("WHATSAPP_API_VERSION", "v21.0")

    def is_configured(self) -> bool:
        return bool(self.token and self.phone_number_id)

    def send_text(self, to_phone: str, body: str) -> ChannelResult:
        if not self.is_configured():
            return ChannelResult(
                sent=False,
                provider="whatsapp_business",
                reason="WhatsApp Business API is not configured.",
            )
        try:
            digits = phone_digits(to_phone)
        except ValidationError as exc:
            return ChannelResult(sent=False, provider="whatsapp_business", reason=str(exc))

        endpoint = (
            f"https://graph.facebook.com/{self.api_version}/{self.phone_number_id}/messages"
        )
        payload = json.dumps(
            {
                "messaging_product": "whatsapp",
                "to": digits,
                "type": "text",
                "text": {"body": body[:1024]},
            }
        ).encode("utf-8")
        req = urlrequest.Request(
            endpoint,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlrequest.urlopen(req, timeout=8) as resp:
                return ChannelResult(sent=200 <= resp.status < 300, provider="whatsapp_business")
        except URLError as exc:
            return ChannelResult(sent=False, provider="whatsapp_business", reason=str(exc))


class SMSClient:
    """Adapter for an HTTP SMS gateway configured via environment variables."""

    def __init__(self):
        self.gateway_url = os.getenv("SMS_GATEWAY_URL", "")
        self.api_key = os.getenv("SMS_API_KEY", "")
        self.sender_id = os.getenv("SMS_SENDER_ID", "BestDoctor")

    def is_configured(self) -> bool:
        return bool(self.gateway_url and self.api_key)

    def send_sms(self, to_phone: str, body: str) -> ChannelResult:
        if not self.is_configured():
            return ChannelResult(
                sent=False, provider="sms", reason="SMS gateway is not configured."
            )
        try:
            digits = phone_digits(to_phone)
        except ValidationError as exc:
            return ChannelResult(sent=False, provider="sms", reason=str(exc))

        payload = json.dumps(
            {
                "sender_id": self.sender_id,
                "to": digits,
                "message": body[:480],
            }
        ).encode("utf-8")
        req = urlrequest.Request(
            self.gateway_url,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlrequest.urlopen(req, timeout=8) as resp:
                return ChannelResult(sent=200 <= resp.status < 300, provider="sms")
        except URLError as exc:
            return ChannelResult(sent=False, provider="sms", reason=str(exc))


def dispatch_external_notification(user, message: str) -> list[ChannelResult]:
    """Dispatch to configured external channels if the user has a valid phone."""
    results = []
    phone = getattr(user, "phone", "")
    if not phone:
        return results
    wa = WhatsAppBusinessClient()
    if wa.is_configured():
        results.append(wa.send_text(phone, message))
    sms = SMSClient()
    if sms.is_configured():
        results.append(sms.send_sms(phone, message))
    return results
