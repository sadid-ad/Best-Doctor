from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from billing.models import PatientSubscription
from care.models import Appointment, AppointmentPayment
from care.services import expire_holds
from directory.models import Doctor
from care.notifications import notify


class Command(BaseCommand):
    help = "Deliver due in-app appointment reminders and membership expiry notices."

    @transaction.atomic
    def handle(self, **options):
        now = timezone.now()
        doctor_ids = AppointmentPayment.objects.filter(
            hold_until__lte=now, appointment__status="pending",
        ).values("appointment__chamber__doctor_id")
        for doctor in Doctor.objects.select_for_update().filter(pk__in=doctor_ids).order_by("pk"):
            expire_holds(doctor.pk)
        reminded = expired = 0
        for appointment in Appointment.objects.select_for_update().filter(status="confirmed", reminder_sent=False, start__gt=now, start__lte=now+timedelta(days=1)).iterator():
            notify(appointment.patient, f"Appointment reminder · {timezone.localtime(appointment.start):%d %b %Y, %H:%M}.")
            appointment.reminder_sent = True
            appointment.save(update_fields=["reminder_sent"])
            reminded += 1
        for membership in PatientSubscription.objects.select_for_update().select_related("payment").filter(expires__lte=now, payment__status="settled", expiry_notified=False).iterator():
            notify(membership.payment.patient, "A subscription term has expired. See your membership history for renewal details.")
            membership.expiry_notified = True
            membership.save(update_fields=["expiry_notified"])
            expired += 1
        self.stdout.write(f"Appointment reminders {reminded}, expired terms {expired}.")
