from datetime import datetime, timedelta
import hashlib
from django.conf import settings
from accounts.activity import record_admin_action
from accounts.rbac import is_admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.core.mail import send_mail
from django.utils import timezone

from billing.patients import features
from directory.models import Chamber, Doctor
from .models import Appointment, AppointmentPayment, AppointmentStatusHistory, Review
from .notifications import notify, notify_admins, payment_notice

SLOT = timedelta(minutes=30)
RELEASED = ("cancelled", "rejected")
PAYMENT_HOLD = timedelta(minutes=15)


def within_schedule(chamber, start):
    local = timezone.localtime(start)
    end = local + SLOT
    last = end - timedelta(microseconds=1)
    if any(local.date() <= leave.date <= last.date() for leave in chamber.doctor.leave_dates.all()):
        return False
    if not chamber.active or any(local.date() <= c.date <= last.date() for c in chamber.closures.all()):
        return False
    for row in chamber.schedules.all():
        day = local.date() - timedelta(days=(local.weekday() - row.weekday) % 7)
        opens = timezone.make_aware(datetime.combine(day, row.opens))
        closes = timezone.make_aware(datetime.combine(day, row.closes))
        if closes <= opens:
            closes += timedelta(days=1)
        if opens <= local and end <= closes:
            return True
    return False


def visible_appointments(user, rights, *, include_history=False):
    mine = Q(patient=user)
    if not include_history and "history" not in rights:
        mine &= Q(status__in=["pending","confirmed"]) | Q(payment__isnull=False)
    return Appointment.objects.filter(mine | Q(chamber__doctor__owner=user))


def reserved_appointments():
    return Appointment.objects.exclude(status__in=RELEASED).exclude(
        status="pending", payment__hold_until__lte=timezone.now(),
        payment__status__in=("pending", "failed", "on-hold")
    )


def expire_holds(doctor_id):
    # The caller holds the doctor row lock, as do checkout, booking and payment updates.
    holds = AppointmentPayment.objects.filter(
        appointment__chamber__doctor_id=doctor_id, appointment__status="pending",
        hold_until__lte=timezone.now(), status__in=("pending", "failed", "on-hold"),
    ).select_related("appointment")
    for payment in holds:
        booking = payment.appointment
        booking.status = "cancelled"
        booking.save(update_fields=["status"])
        payment.status = "expired"
        payment.save(update_fields=["status"])
        record(booking, None)


def validate_slot(chamber, start, exclude=None):
    local = timezone.localtime(start)
    if start <= timezone.now() or local.minute not in (0, 30) or local.second or local.microsecond:
        raise ValidationError("Choose a future half-hour slot.")
    if not within_schedule(chamber, start):
        raise ValidationError("The full appointment must fit inside an open chamber session.")
    busy = reserved_appointments().filter(chamber__doctor_id=chamber.doctor_id, start__gt=start-SLOT, start__lt=start+SLOT)
    if busy.exclude(pk=exclude).exists():
        raise ValidationError("The doctor is already booked during this time.")


def record(booking, actor):
    history = AppointmentStatusHistory.objects.create(appointment=booking, actor=actor, status=booking.status, start=booking.start)
    event = {
        "pending": "appointment_booked", "confirmed": "appointment_confirmed", "cancelled": "appointment_cancelled",
    }.get(booking.status, "appointment_updated")
    values = {"key": f"appointment-history:{history.pk}", "reference": booking.pk,
              "when": timezone.localtime(booking.start).strftime("%d %b %Y %H:%M")}
    if booking.patient_id:
        notify(booking.patient, event=event, **values)
    elif booking.email:
        event_label = {
            "appointment_booked": "received",
            "appointment_confirmed": "confirmed",
            "appointment_cancelled": "cancelled",
        }.get(event, "updated")
        message = f"Your appointment #{booking.pk} with {booking.chamber.doctor.name} at {booking.chamber.name} is {event_label} for {timezone.localtime(booking.start):%d %b %Y %H:%M} (Bangladesh time)."
        transaction.on_commit(lambda: send_mail(
            "Best Doctor appointment update", message, None, [booking.email], fail_silently=True,
        ))
    owner = booking.chamber.doctor.owner
    if owner:
        notify(owner, event=event, **values)
    if event == "appointment_cancelled" and actor and actor.role == "doctor":
        notify_admins("doctor_cancelled", **values)


@transaction.atomic
def reserve(user, data, *, expected_fee=None, require_plan=True, guest_access_key=""):
    rights = features(user)
    if ((user is None and not guest_access_key) or
            (user is not None and user.role != "patient") or
            (require_plan and "booking" not in rights)):
        raise PermissionDenied("An active appointment booking plan is required.")
    doctor = Doctor.public().select_for_update(of=("self",)).filter(pk=data["chamber"].doctor_id).first()
    if not doctor:
        raise ValidationError("This doctor is no longer available.")
    chamber = Chamber.objects.filter(pk=data["chamber"].pk, doctor=doctor).first()
    if not chamber:
        raise ValidationError("This chamber is no longer available.")
    fee = chamber.consultation_fee
    if fee is None:
        raise ValidationError("This chamber has no published consultation fee.")
    if expected_fee is not None and expected_fee != fee:
        raise ValidationError("The consultation fee changed. Review the updated price before booking.")
    expire_holds(doctor.pk)
    validate_slot(chamber, data["start"])
    try:
        with transaction.atomic():
            booking = Appointment.objects.create(
                **{**data, "chamber": chamber, "email": data.get("email") or (user.email if user else "")},
                patient=user, fee=fee, priority="priority" in rights,
                status="pending" if fee else "confirmed",
                guest_access_hash=hashlib.sha256(guest_access_key.encode()).hexdigest() if guest_access_key else None,
            )
            if fee:
                payment = AppointmentPayment.objects.create(
                    appointment=booking, amount=fee, hold_until=min(timezone.now() + PAYMENT_HOLD, booking.start),
                )
                payment_notice("appointment", payment.pk, "payment_new")
    except IntegrityError as exc:
        raise ValidationError("This time has already been reserved.") from exc
    record(booking, user)
    values = {"key": f"new-appointment:{booking.pk}", "reference": booking.pk,
              "when": timezone.localtime(booking.start).strftime("%d %b %Y %H:%M")}
    if booking.status == "confirmed" and booking.patient_id:
        notify(booking.patient, event="appointment_booked", **values)
    notify_admins("appointment_booked", **values)
    return booking


@transaction.atomic
def update_booking(booking_id, actor, status, start=None):
    doctor_id = Appointment.objects.values_list("chamber__doctor_id", flat=True).get(pk=booking_id)
    doctor = Doctor.objects.select_for_update().get(pk=doctor_id)
    expire_holds(doctor.pk)
    booking = Appointment.objects.select_for_update(of=("self",)).select_related("chamber__doctor").get(pk=booking_id)
    admin_action = is_admin(actor) and actor.has_perm("care.change_appointment")
    manager = actor.pk == booking.chamber.doctor.owner_id or admin_action
    if not manager and (actor.pk != booking.patient_id or status != "cancelled"):
        raise PermissionDenied
    if booking.status not in ("pending","confirmed"):
        raise ValidationError("This appointment is closed.")
    payment = getattr(booking, "payment", None)
    if payment and payment.status != "settled" and status in ("confirmed", "rescheduled"):
        raise ValidationError("Payment must be verified before confirming or rescheduling this appointment.")
    if status == "cancelled":
        if not manager and booking.start <= timezone.now() + timedelta(hours=settings.CANCELLATION_HOURS):
            raise ValidationError("The patient cancellation window has closed.")
    elif status == "rescheduled":
        validate_slot(booking.chamber, start, exclude=booking.pk)
        booking.start, booking.reminder_sent = start, False
        status = "confirmed"
    elif (booking.status,status) not in {("pending","confirmed"),("pending","rejected"),("confirmed","completed"),("confirmed","no_show")}:
        raise ValidationError("This status change is unavailable.")
    elif status in ("completed","no_show") and booking.start > timezone.now():
        raise ValidationError("The appointment has not started yet.")
    booking.status = status
    booking.save(update_fields=["start","status","reminder_sent"])
    if payment and status in RELEASED:
        payment.status = "refund_required" if payment.status == "settled" else "cancelled"
        payment.save(update_fields=["status"])
    record(booking, actor)
    if admin_action:
        record_admin_action(actor, booking, "appointment_" + booking.status)
    return booking


def eligible_visits(user, doctor):
    return Appointment.objects.filter(patient=user, chamber__doctor=doctor, status="completed", review__isnull=True).order_by("-start")


@transaction.atomic
def submit_review(user, doctor, values, appointment=None):
    visits = eligible_visits(user, doctor).select_for_update(of=("self",))
    visit = visits.filter(pk=appointment).first() if appointment else visits.first()
    if not visit:
        raise ValidationError("Choose one of your completed, unreviewed appointments.")
    try:
        with transaction.atomic():
            return Review.objects.create(patient=user, doctor=doctor, appointment=visit, **values)
    except IntegrityError as exc:
        raise ValidationError("This appointment already has a review.") from exc
