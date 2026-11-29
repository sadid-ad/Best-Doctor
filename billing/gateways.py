"""Configurable payment gateway adapters for SSLCommerz, bKash, Nagad, and Stripe.

No gateway credentials are hardcoded. Each adapter checks environment-backed
settings and refuses initiation or verification unless properly configured.
"""

from dataclasses import dataclass
from decimal import Decimal
import hmac
import hashlib
import os


class GatewayError(Exception):
    """Raised when a payment gateway is unconfigured or rejects a request."""


@dataclass
class GatewayInitResult:
    redirect_url: str
    session_key: str = ""
    raw_status: str = "initiated"


@dataclass
class GatewayVerifyResult:
    verified: bool
    amount: Decimal
    reference: str
    provider_status: str


class BaseGateway:
    provider_name = ""

    def is_configured(self) -> bool:
        return False

    def initiate(self, payment, callback_url: str, cancel_url: str) -> GatewayInitResult:
        if not self.is_configured():
            raise GatewayError(
                f"{self.provider_name} gateway is not configured. Use manual receipt verification."
            )
        raise GatewayError(f"{self.provider_name} initiation requires live merchant integration.")

    def verify_callback(self, payload: dict, signature: str = "") -> GatewayVerifyResult:
        if not self.is_configured():
            raise GatewayError(f"{self.provider_name} gateway is not configured.")
        raise GatewayError(f"{self.provider_name} verification requires live merchant callback.")

    def refund(self, payment, amount: Decimal) -> bool:
        if not self.is_configured():
            raise GatewayError(f"{self.provider_name} gateway is not configured.")
        raise GatewayError(f"{self.provider_name} refund requires live merchant integration.")


class SSLCommerzGateway(BaseGateway):
    provider_name = "SSLCommerz"

    def __init__(self):
        self.store_id = os.getenv("SSLCOMMERZ_STORE_ID", "")
        self.store_password = os.getenv("SSLCOMMERZ_STORE_PASSWORD", "")
        self.sandbox = os.getenv("SSLCOMMERZ_SANDBOX", "1") == "1"

    def is_configured(self) -> bool:
        return bool(self.store_id and self.store_password)


class BkashGateway(BaseGateway):
    provider_name = "bKash"

    def __init__(self):
        self.app_key = os.getenv("BKASH_APP_KEY", "")
        self.app_secret = os.getenv("BKASH_APP_SECRET", "")
        self.username = os.getenv("BKASH_USERNAME", "")
        self.password = os.getenv("BKASH_PASSWORD", "")
        self.sandbox = os.getenv("BKASH_SANDBOX", "1") == "1"

    def is_configured(self) -> bool:
        return bool(self.app_key and self.app_secret and self.username and self.password)


class NagadGateway(BaseGateway):
    provider_name = "Nagad"

    def __init__(self):
        self.merchant_id = os.getenv("NAGAD_MERCHANT_ID", "")
        self.public_key = os.getenv("NAGAD_PUBLIC_KEY", "")
        self.private_key = os.getenv("NAGAD_PRIVATE_KEY", "")
        self.sandbox = os.getenv("NAGAD_SANDBOX", "1") == "1"

    def is_configured(self) -> bool:
        return bool(self.merchant_id and self.public_key and self.private_key)


class StripeGateway(BaseGateway):
    provider_name = "Stripe"

    def __init__(self):
        self.secret_key = os.getenv("STRIPE_SECRET_KEY", "")
        self.webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")

    def is_configured(self) -> bool:
        return bool(self.secret_key and self.webhook_secret)

    def verify_signature(self, payload_bytes: bytes, sig_header: str) -> bool:
        """Verify Stripe-style HMAC-SHA256 webhook signature when configured."""
        if not self.webhook_secret or not sig_header:
            return False
        parts = dict(item.split("=", 1) for item in sig_header.split(",") if "=" in item)
        timestamp = parts.get("t", "")
        v1 = parts.get("v1", "")
        if not timestamp or not v1:
            return False
        signed_payload = f"{timestamp}.".encode("utf-8") + payload_bytes
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, v1)


GATEWAYS = {
    "SSLCommerz": SSLCommerzGateway,
    "bKash": BkashGateway,
    "Nagad": NagadGateway,
    "Stripe": StripeGateway,
}


def get_gateway(provider: str) -> BaseGateway:
    cls = GATEWAYS.get(provider)
    if not cls:
        raise GatewayError(f"Unsupported payment gateway: {provider}")
    return cls()
