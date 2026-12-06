from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import override
from django.views.decorators.cache import never_cache

from billing import woocommerce
from directory.models import Doctor
from publishing.i18n import get_lang
from .models import Appointment, AppointmentPayment
from .notifications import payment_notice
from .services import expire_holds, record, validate_slot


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
    payment.save(update_fields=["order_id", "payment_url"])
    return payment.payment_url


@login_required
@never_cache
@transaction.atomic
def checkout(request, pk):
    booking = get_object_or_404(
        Appointment.objects.select_related("chamber__doctor", "chamber__location__district", "chamber__hospital__location__district"),
        pk=pk, patient=request.user,
    )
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
        try:
            with transaction.atomic():
                url = payment_url(payment, booking)
            return redirect(url)
        except (woocommerce.WooCommerceError, IntegrityError):
            error = True
            payment_notice("appointment-init", payment.pk, "payment_failed")
    with override(get_lang(request)):
        return render(request, "care/checkout.html", {
            "booking": booking, "payment": payment, "error": error, "status_error": status_error,
            "can_check_payment": can_check_payment,
            "hold_open": bool(payment and payment.hold_until > timezone.now()),
        })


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
    if status == "refunded" or remote.get("refunds"):
        if payment.status != "refunded":
            payment.status = "refunded"
            payment.save(update_fields=["status"])
            if booking.status in ("pending", "confirmed") and booking.start > timezone.now():
                booking.status = "cancelled"
                booking.save(update_fields=["status"])
                record(booking, None)
        return
    if payment.transaction_id or payment.status == "refunded":
        return
    capture = woocommerce.verified_capture(remote)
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
        if can_confirm or booking.status == "pending":
            booking.status = "confirmed" if can_confirm else "cancelled"
            booking.save(update_fields=["status"])
            record(booking, None)
    elif booking.status == "pending" and status in ("pending", "failed", "on-hold", "cancelled"):
        payment.status = status
        payment.save(update_fields=["status"])
        if status == "failed":
            payment_notice("appointment", payment.pk, "payment_failed", booking.patient)
        if status == "cancelled":
            booking.status = "cancelled"
            booking.save(update_fields=["status"])
            record(booking, None)
