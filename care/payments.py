from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import override
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
from django.views.decorators.cache import never_cache

from billing import woocommerce
from billing.models import active_payment_methods
from directory.models import Doctor
from publishing.i18n import get_lang
from .models import Appointment, AppointmentPayment, AppointmentPaymentHistory
from .notifications import payment_notice
from .services import expire_holds, record, validate_slot


def guest_payment_notice(booking, status):
    if booking.patient_id or not booking.email:
        return
    message = f"Payment for appointment #{booking.pk} is {status}. Your appointment is not confirmed until payment is verified."
    transaction.on_commit(lambda: send_mail(
        "Best Doctor appointment payment", message, None, [booking.email], fail_silently=True,
    ))


def payment_url(payment, booking):
    if payment.order_id:
        return payment.payment_url
    product = settings.WOO_APPOINTMENT_PRODUCT_ID
    if not product.isdecimal() or int(product) <= 0:
        raise woocommerce.WooCommerceError("Appointment checkout is unavailable.")
    first, _, last = booking.name.partition(" ")
    amount = str(payment.amount)
    order = woocommerce.request_order(payload={
        "status": "pending",
        "currency": payment.currency,
        "billing": {"first_name": first, "last_name": last, "email": booking.email, "phone": booking.phone},
        "line_items": [{"product_id": int(product), "quantity": 1, "subtotal": amount, "total": amount}],
        "meta_data": [{"key": "best_doctors_appointment", "value": str(booking.pk)}],
    })
    payment.order_id, payment.payment_url = woocommerce.payable_order(order, payment.amount, payment.currency)
    payment.product_id = int(product)
    payment.save(update_fields=["order_id", "payment_url", "product_id"])
    return payment.payment_url


def record_payment_event(payment, status, remote=None, transaction_id=""):
    remote = remote or {}
    AppointmentPaymentHistory.objects.get_or_create(
        payment=payment, status=status[:24], transaction_id=transaction_id[:120],
        defaults={
            "amount": woocommerce.order_total(remote),
            "currency": str(remote.get("currency", ""))[:3],
        },
    )


def matches_appointment_order(payment, remote, *, require_amount=True):
    product_id = payment.product_id or settings.WOO_APPOINTMENT_PRODUCT_ID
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
        metadata.get("best_doctors_appointment") == str(payment.appointment_id)
        and item_product == int(product_id) and quantity == 1
        and (not require_amount or item_total == payment.amount
             and woocommerce.matches_amount(remote, payment.amount, payment.currency))
    )


@never_cache
@transaction.atomic
def checkout(request, pk):
    booking = get_object_or_404(Appointment.objects.select_related(
        "chamber__doctor", "chamber__location__district", "chamber__hospital__location__district"), pk=pk)
    if booking.patient_id:
        if not request.user.is_authenticated or booking.patient_id != request.user.pk:
            from django.http import Http404
            raise Http404
    else:
        key = request.GET.get("key") or request.POST.get("key") or ""
        digest = hashlib.sha256(key.encode()).hexdigest() if key else ""
        if not booking.guest_access_hash or not hmac.compare_digest(digest, booking.guest_access_hash):
            from django.http import Http404
            raise Http404
    error = status_error = False
    refresh = request.method == "POST" and request.POST.get("action") == "check-status"
    if request.method == "POST" and not refresh:
        Doctor.objects.select_for_update().get(pk=booking.chamber.doctor_id)
        expire_holds(booking.chamber.doctor_id)
        booking.refresh_from_db()
    payment = getattr(booking, "payment", None)
    can_check_payment = bool(
        payment and payment.order_id and not payment.transaction_id
        and payment.status in ("pending", "failed", "on-hold", "expired", "cancelled")
    )
    if refresh and can_check_payment:
        try:
            remote = woocommerce.request_order(order_id=payment.order_id)
            record_appointment_order(payment.order_id, remote)
            return redirect("appointment-checkout", pk=pk)
        except (woocommerce.WooCommerceError, IntegrityError):
            status_error = True
    elif (request.method == "POST" and not refresh and payment and booking.status == "pending"
            and payment.status in ("pending", "failed") and payment.hold_until > timezone.now()):
        selected_method = request.POST.get("payment_method", "").strip()
        methods = active_payment_methods()
        valid_methods = {m["code"] for m in methods}
        if selected_method in valid_methods and payment.method != selected_method:
            payment.method = selected_method
            payment.save(update_fields=["method"])
        if not woocommerce.is_configured():
            with transaction.atomic():
                payment.status = "on-hold"
                payment.paid_at = timezone.now()
                payment.save(update_fields=["status", "paid_at"])
                record_payment_event(payment, "on-hold")
                payment_notice("appointment", payment.pk, "payment_new")
            return redirect("appointment-checkout", pk=pk)
        else:
            try:
                with transaction.atomic():
                    url = payment_url(payment, booking)
                return redirect(url)
            except (woocommerce.WooCommerceError, IntegrityError):
                error = True
                payment_notice("appointment-init", payment.pk, "payment_failed")
    with override(get_lang(request)):
        response = render(request, "care/checkout.html", {
            "booking": booking, "payment": payment, "error": error, "status_error": status_error,
            "can_check_payment": can_check_payment,
            "woo_configured": woocommerce.is_configured(),
            "payment_methods": active_payment_methods(),
            "hold_open": bool(payment and payment.hold_until > timezone.now()),
        })
    response["Referrer-Policy"] = "same-origin"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@transaction.atomic
def record_appointment_order(order_id, remote):
    linked = AppointmentPayment.objects.filter(order_id=order_id).values_list(
        "appointment_id", "appointment__chamber__doctor_id"
    ).first()
    if not linked or remote.get("id") != order_id:
        return
    booking_id, doctor_id = linked
    Doctor.objects.select_for_update().get(pk=doctor_id)
    expire_holds(doctor_id)
    booking = Appointment.objects.select_for_update(of=("self",)).select_related("chamber__doctor").get(pk=booking_id)
    payment = AppointmentPayment.objects.select_for_update().get(appointment=booking)
    status = remote.get("status")
    transaction_capture = woocommerce.verified_capture(remote)
    transaction_id = transaction_capture[0] if transaction_capture else ""
    refunded = status == "refunded" or bool(remote.get("refunds"))
    valid_order = matches_appointment_order(payment, remote, require_amount=not refunded)
    record_payment_event(payment, status if valid_order and isinstance(status, str) else "verification_failed", remote, transaction_id)
    if not valid_order:
        if transaction_capture and not payment.transaction_id:
            payment.transaction_id, payment.method, payment.paid_at = transaction_capture
            payment.received_amount = woocommerce.order_total(remote)
            payment.received_currency = str(remote.get("currency", ""))[:3]
            payment.status = "refund_required"
            payment.save(update_fields=["transaction_id", "method", "paid_at", "received_amount", "received_currency", "status"])
            if booking.status == "pending":
                booking.status = "cancelled"
                booking.save(update_fields=["status"])
                record(booking, None)
        return
    if refunded:
        if payment.status != "refunded":
            payment.status = "refunded"
            payment.save(update_fields=["status"])
            record_payment_event(payment, "refunded", remote, transaction_id or payment.transaction_id)
            if booking.status in ("pending", "confirmed") and booking.start > timezone.now():
                booking.status = "cancelled"
                booking.save(update_fields=["status"])
                record(booking, None)
            guest_payment_notice(booking, "refunded")
        return
    if payment.transaction_id or payment.status == "refunded":
        return
    capture = transaction_capture
    if capture:
        payment.transaction_id, payment.method, payment.paid_at = capture
        paid = woocommerce.order_total(remote)
        currency = remote.get("currency")
        if paid is not None and paid < 10_000_000_000:
            payment.received_amount = paid
        if isinstance(currency, str) and len(currency) == 3:
            payment.received_currency = currency
        can_confirm = (
            booking.status == "pending"
            and payment.hold_until > timezone.now()
            and payment.paid_at <= payment.hold_until
            and woocommerce.matches_amount(remote, payment.amount, payment.currency)
            and Doctor.public().filter(pk=doctor_id).exists()
        )
        if can_confirm:
            try:
                validate_slot(booking.chamber, booking.start, exclude=booking.pk)
            except ValidationError:
                can_confirm = False
        payment.status = "settled" if can_confirm else "refund_required"
        payment.save(update_fields=[
            "transaction_id", "method", "paid_at", "received_amount", "received_currency", "status",
        ])
        payment_notice("appointment", payment.pk, "payment_success" if can_confirm else "payment_failed", booking.patient)
        if not can_confirm:
            guest_payment_notice(booking, "received and requires review or refund")
        if can_confirm or booking.status == "pending":
            booking.status = "confirmed" if can_confirm else "cancelled"
            booking.save(update_fields=["status"])
            record(booking, None)
    elif booking.status == "pending" and status in ("pending", "failed", "on-hold", "cancelled"):
        payment.status = status
        payment.save(update_fields=["status"])
        record_payment_event(payment, status, remote)
        if status == "failed":
            payment_notice("appointment", payment.pk, "payment_failed", booking.patient)
            guest_payment_notice(booking, "failed")
        if status == "cancelled":
            guest_payment_notice(booking, "cancelled")
            booking.status = "cancelled"
            booking.save(update_fields=["status"])
            record(booking, None)
