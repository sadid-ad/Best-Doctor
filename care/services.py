from datetime import datetime, timedelta
from django.conf import settings
from accounts.activity import record_admin_action
from accounts.rbac import is_admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from billing.patients import features
from directory.models import Chamber, Doctor
from .models import Appointment, AppointmentStatusHistory, Review
from .notifications import notify

SLOT = timedelta(minutes=30)
RELEASED = ("cancelled", "rejected")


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


def visible_appointments(user, rights):
    from django.db.models import Q
    mine = Q(patient=user)
    if "history" not in rights:
        mine &= Q(status__in=["pending","confirmed"])
    return Appointment.objects.filter(mine | Q(chamber__doctor__owner=user))


def validate_slot(chamber, start, exclude=None):
    local = timezone.localtime(start)
    if start <= timezone.now() or local.minute not in (0, 30) or local.second or local.microsecond:
        raise ValidationError("Choose a future half-hour slot.")
    if not within_schedule(chamber, start):
        raise ValidationError("The full appointment must fit inside an open chamber session.")
    busy = Appointment.objects.filter(chamber__doctor_id=chamber.doctor_id, start__gt=start-SLOT, start__lt=start+SLOT).exclude(status__in=RELEASED)
    if busy.exclude(pk=exclude).exists():
        raise ValidationError("The doctor is already booked during this time.")


def record(booking, actor):
    AppointmentStatusHistory.objects.create(appointment=booking, actor=actor, status=booking.status, start=booking.start)
    recipients = {booking.patient_id: booking.patient}
    owner = booking.chamber.doctor.owner
    if owner:
        recipients[owner.pk] = owner
    for user in recipients.values():
        notify(user, f"Appointment #{booking.pk} · {booking.status} · {timezone.localtime(booking.start):%Y-%m-%d %H:%M}.")


@transaction.atomic
def reserve(user, data):
    rights = features(user)
    if "booking" not in rights:
        raise PermissionDenied("An active appointment booking plan is required.")
    doctor = Doctor.public().select_for_update(of=("self",)).filter(pk=data["chamber"].doctor_id).first()
    if not doctor:
        raise ValidationError("This doctor is no longer available.")
    chamber = Chamber.objects.filter(pk=data["chamber"].pk, doctor=doctor).first()
    if not chamber:
        raise ValidationError("This chamber is no longer available.")
    validate_slot(chamber, data["start"])
    try:
        with transaction.atomic():
            booking = Appointment.objects.create(**{**data, "chamber": chamber}, patient=user, fee=chamber.fee, priority="priority" in rights)
    except IntegrityError as exc:
        raise ValidationError("This time has already been reserved.") from exc
    record(booking, user)
    return booking


@transaction.atomic
def update_booking(booking_id, actor, status, start=None):
    booking = Appointment.objects.select_for_update(of=("self",)).select_related("chamber__doctor").get(pk=booking_id)
    admin_action = is_admin(actor) and actor.has_perm("care.change_appointment")
    manager = actor.pk == booking.chamber.doctor.owner_id or admin_action
    if not manager and (actor.pk != booking.patient_id or status != "cancelled"):
        raise PermissionDenied
    if booking.status not in ("pending","confirmed"):
        raise ValidationError("This appointment is closed.")
    if status == "cancelled":
        if not manager and booking.start <= timezone.now() + timedelta(hours=settings.CANCELLATION_HOURS):
            raise ValidationError("The patient cancellation window has closed.")
    elif status == "rescheduled":
        Doctor.objects.select_for_update().get(pk=booking.chamber.doctor_id)
        validate_slot(booking.chamber, start, exclude=booking.pk)
        booking.start, booking.reminder_sent = start, False
        status = "confirmed"
    elif (booking.status,status) not in {("pending","confirmed"),("pending","rejected"),("confirmed","completed"),("confirmed","no_show")}:
        raise ValidationError("This status change is unavailable.")
    elif status in ("completed","no_show") and booking.start > timezone.now():
        raise ValidationError("The appointment has not started yet.")
    booking.status = status
    booking.save(update_fields=["start","status","reminder_sent"])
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
