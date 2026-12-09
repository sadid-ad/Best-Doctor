import base64
import hashlib
import hmac
import json
import logging
from datetime import timezone
from decimal import Decimal, InvalidOperation
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from directory.models import Doctor
from care.notifications import payment_notice, profile_submitted
from .models import Payment, PlanRequest, WooDoctorOrder, WooDoctorPaymentEvent
from .reconciliation import reconcile

logger = logging.getLogger(__name__)

SUPPORTED_PAYMENT_METHODS = (
    ("visa", "Visa Card"),
    ("bkash", "bKash"),
    ("nagad", "Nagad"),
    ("rocket", "Rocket"),
)


class WooCommerceError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def store_origin(url):
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname and not (parsed.username or parsed.password):
            return parsed.scheme, parsed.hostname, parsed.port or 443
    except ValueError:
        pass
    return None


def is_configured():
    return bool(
        settings.WOO_STORE_URL and store_origin(settings.WOO_STORE_URL)
        and settings.WOO_KEY and settings.WOO_SECRET and settings.WOO_WEBHOOK_SECRET
        and settings.WOO_PAYMENT_METHODS
    )


def request_order(order_id=None, payload=None):
    if not is_configured():
        raise WooCommerceError("WooCommerce checkout is unavailable.")
    path = f"/wp-json/wc/v3/orders{f'/{order_id}' if order_id else ''}"
    credentials = base64.b64encode(f"{settings.WOO_KEY}:{settings.WOO_SECRET}".encode()).decode("ascii")
    request = Request(
        settings.WOO_STORE_URL.rstrip("/") + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Basic {credentials}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            data = json.load(response)
    except (URLError, TimeoutError, ValueError, OSError) as error:
        raise WooCommerceError("WooCommerce could not confirm the order.") from error
    if not isinstance(data, dict):
        raise WooCommerceError("WooCommerce returned an invalid order.")
    return data


def order_total(payload):
    try:
        total = Decimal(payload.get("total", ""))
    except (InvalidOperation, TypeError):
        return None
    return total if total.is_finite() and total > 0 else None


def matches_amount(payload, amount, currency):
    return amount is not None and payload.get("currency") == currency and order_total(payload) == amount


def matches_quote(record, payload):
    return matches_amount(payload, record.quoted_usd, "USD")


def payable_order(remote, amount, currency):
    link = remote.get("payment_url") or ""
    order_id = remote.get("id")
    origin = store_origin(link)
    if (type(order_id) is not int or order_id <= 0 or not matches_amount(remote, amount, currency)
            or remote.get("status") != "pending" or not origin or len(link) > 2048
            or origin != store_origin(settings.WOO_STORE_URL)):
        raise WooCommerceError("WooCommerce did not return a payable order at the quoted price.")
    return order_id, link


def verified_capture(remote):
    method = remote.get("payment_method")
    reference = remote.get("transaction_id")
    paid_at = remote.get("date_paid_gmt")
    try:
        paid_at = parse_datetime(paid_at) if isinstance(paid_at, str) else None
    except ValueError:
        paid_at = None
    if (remote.get("status") in ("processing", "completed") and paid_at
            and isinstance(reference, str) and 0 < len(reference.strip()) <= 120
            and isinstance(method, str) and method in settings.WOO_PAYMENT_METHODS):
        return reference.strip(), method[:80], paid_at if paid_at.tzinfo else paid_at.replace(tzinfo=timezone.utc)
    return None


def matches_doctor_order(order, remote):
    """Bind the settled Woo order to this request, plan product and exact quote."""
    product_id = order.product_id or settings.WOO_DOCTOR_PRODUCTS.get(order.request.plan.code, "")
    if not str(product_id).isdecimal() or int(product_id) <= 0:
        return False
    metadata = remote.get("meta_data")
    metadata = {row.get("key"): str(row.get("value")) for row in metadata or [] if isinstance(row, dict)}
    items = remote.get("line_items")
    if not isinstance(items, list) or len(items) != 1:
        return False
    item = items[0]
    try:
        item_total = Decimal(item.get("total", ""))
        quantity = int(item.get("quantity"))
        item_product = int(item.get("product_id"))
    except (InvalidOperation, TypeError, ValueError, AttributeError):
        return False
    return (
        metadata.get("best_doctors_request") == str(order.request_id)
        and item_product == int(product_id) and quantity == 1
        and item_total == order.request.quoted_usd
        and matches_quote(order.request, remote)
    )


def record_payment_event(order, remote):
    status = remote.get("status")
    if not isinstance(status, str):
        status = "unknown"
    capture = verified_capture(remote)
    WooDoctorPaymentEvent.objects.get_or_create(
        order=order, status=status[:20],
        transaction_id=capture[0] if capture else "",
        defaults={
            "amount": order_total(remote), "currency": str(remote.get("currency", ""))[:3],
            "payment_method": capture[1] if capture else str(remote.get("payment_method", ""))[:80],
        },
    )


def checkout_url(order, doctor):
    if order.order_id:
        return order.payment_url
    product_id = settings.WOO_DOCTOR_PRODUCTS.get(order.request.plan.code, "")
    if not product_id.isdecimal() or int(product_id) <= 0:
        raise WooCommerceError("No WooCommerce product is configured for this plan.")
    amount = str(order.request.quoted_usd)
    remote = request_order(payload={
        "status": "pending",
        "currency": "USD",
        "billing": {
            "first_name": doctor.owner.first_name,
            "last_name": doctor.owner.last_name,
            "email": doctor.review_email,
            "phone": doctor.owner.phone or doctor.phone,
        },
        "line_items": [{"product_id": int(product_id), "quantity": 1, "subtotal": amount, "total": amount}],
        "meta_data": [{"key": "best_doctors_request", "value": str(order.request_id)}],
    })
    order.order_id, order.payment_url = payable_order(remote, order.request.quoted_usd, "USD")
    order.product_id = int(product_id)
    order.save(update_fields=["order_id", "payment_url", "product_id"])
    payment_notice("doctor", order.request_id, "payment_new")
    return order.payment_url


@transaction.atomic
def record_order(woo_id, remote):
    linked = WooDoctorOrder.objects.filter(order_id=woo_id).values_list(
        "request_id", "request__doctor_id"
    ).first()
    if not linked or remote.get("id") != woo_id:
        return
    request_id, doctor_id = linked
    doctor = Doctor.objects.select_for_update().get(pk=doctor_id)
    record = PlanRequest.objects.select_for_update().get(pk=request_id)
    order = WooDoctorOrder.objects.select_for_update().get(request=record)
    if not matches_doctor_order(order, remote):
        record_payment_event(order, remote)
        if verified_capture(remote):
            payment_notice("doctor", record.pk, "payment_failed")
        return
    status = remote.get("status")
    record_payment_event(order, remote)
    if status == "refunded" or remote.get("refunds"):
        order.status = "refunded"
        order.save(update_fields=["status"])
        if record.subscription_id:
            Payment.objects.filter(subscription_id=record.subscription_id).update(status="refunded")
        elif doctor.status == "pending":
            doctor.status = "inactive"
            doctor.save(update_fields=["status"])
        return
    if order.status in ("settled", "refunded") or record.status != "pending":
        return
    capture = verified_capture(remote)
    if capture:
        order.status = "settled"
        order.amount = order_total(remote)
        order.currency = remote["currency"]
        order.transaction_id, order.payment_method, order.paid_at = capture
        order.save(update_fields=["status", "transaction_id", "amount", "currency", "payment_method", "paid_at"])
        payment_notice("doctor", record.pk, "payment_success", doctor.owner)
        if doctor.status == "inactive":
            doctor.status = "pending"
            doctor.save(update_fields=["status"])
            if order.requires_profile_review:
                profile_submitted(doctor)
        elif doctor.status == "approved":
            try:
                reconcile(request_id, None, {}, verified_woo=True)
            except ValidationError:
                logger.warning("Verified WooCommerce plan request %s needs administrative review.", request_id)
    elif status in ("failed", "pending", "on-hold", "cancelled"):
        order.status = status
        order.save(update_fields=["status"])
        if status == "failed":
            payment_notice("doctor", record.pk, "payment_failed", doctor.owner)


@csrf_exempt
@require_POST
def order_webhook(request):
    # WooCommerce pings the endpoint when a webhook is initially enabled.
    if request.content_type == "application/x-www-form-urlencoded":
        return HttpResponse(status=204)
    if not is_configured():
        return HttpResponse(status=503)
    body = request.body
    if len(body) > 1_000_000:
        return HttpResponse(status=413)
    digest = base64.b64encode(
        hmac.new(settings.WOO_WEBHOOK_SECRET.encode(), body, hashlib.sha256).digest()
    ).decode("ascii")
    if not hmac.compare_digest(digest.encode(), request.headers.get("X-WC-Webhook-Signature", "").encode()):
        return HttpResponse(status=403)
    if request.headers.get("X-WC-Webhook-Topic") != "order.updated":
        return HttpResponse(status=204)
    try:
        payload = json.loads(body)
        woo_id = payload.get("id") if isinstance(payload, dict) else None
    except (ValueError, UnicodeError):
        return HttpResponse(status=400)
    if type(woo_id) is not int or woo_id <= 0:
        return HttpResponse(status=400)
    from care.models import AppointmentPayment
    from care.payments import record_appointment_order

    if WooDoctorOrder.objects.filter(order_id=woo_id).exists():
        handler = record_order
    elif AppointmentPayment.objects.filter(order_id=woo_id).exists():
        handler = record_appointment_order
    else:
        return HttpResponse(status=204)
    try:
        handler(woo_id, request_order(order_id=woo_id))
    except WooCommerceError:
        return HttpResponse(status=503)
    except IntegrityError:
        return HttpResponse(status=409)
    return HttpResponse(status=204)
