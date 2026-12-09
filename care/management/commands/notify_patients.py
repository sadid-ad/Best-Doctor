from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from billing.models import PatientSubscription, Payment, Subscription
from care.models import Appointment, AppointmentPayment
from care.services import expire_holds
from directory.models import Doctor
from care.notifications import dispatch_queued, notify


class Command(BaseCommand):
    help = "Queue appointment and subscription reminders and process pending deliveries."

    def handle(self, **options):
        self.queue_due_notifications()
        dispatch_queued()

    @transaction.atomic
    def queue_due_notifications(self):
        now = timezone.now()
        doctor_ids = AppointmentPayment.objects.filter(
            hold_until__lte=now, appointment__status="pending",
        ).values("appointment__chamber__doctor_id")
        for doctor in Doctor.objects.select_for_update().filter(pk__in=doctor_ids).order_by("pk"):
            expire_holds(doctor.pk)
        reminded = expired = 0
        appointments = Appointment.objects.select_for_update(of=("self",)).select_related("patient").filter(
            patient__isnull=False, status="confirmed", reminder_sent=False, start__gt=now, start__lte=now + timedelta(days=1),
        ).order_by("pk")
        for appointment in appointments.iterator():
            notify(
                appointment.patient, event="appointment_reminder",
                key=f"appointment-reminder:{appointment.pk}:{appointment.start.isoformat()}",
                reference=appointment.pk, when=timezone.localtime(appointment.start).strftime("%d %b %Y %H:%M"),
            )
            appointment.reminder_sent = True
            appointment.save(update_fields=["reminder_sent"])
            reminded += 1
        for membership in PatientSubscription.objects.select_for_update().select_related("payment").filter(expires__lte=now, payment__status="settled", expiry_notified=False).iterator():
            notify(membership.payment.patient, event="subscription_expired", key=f"patient-expiry:{membership.pk}", reference=membership.pk)
            membership.expiry_notified = True
            membership.save(update_fields=["expiry_notified"])
            expired += 1
        reminder_deadline = now + timedelta(days=7)
        patient_terms = PatientSubscription.objects.filter(
            starts__lte=now, expires__gt=now, expires__lte=reminder_deadline, payment__status="settled",
        ).select_related("payment__patient").order_by("pk")
        for term in patient_terms.iterator():
            notify(
                term.payment.patient, event="subscription_expiring", key=f"patient-expiring:{term.pk}",
                reference=term.pk, when=timezone.localdate(term.expires).isoformat(),
            )
        doctor_terms = Subscription.active().filter(
            doctor__owner__isnull=False, expires__lte=reminder_deadline,
        ).select_related("doctor__owner").order_by("pk")
        for term in doctor_terms.iterator():
            notify(
                term.doctor.owner, event="subscription_expiring", key=f"doctor-expiry:{term.pk}",
                reference=term.pk, when=timezone.localdate(term.expires).isoformat(),
            )
        settled = Payment.objects.filter(subscription_id=OuterRef("pk"), status="settled")
        expired_doctor_terms = Subscription.objects.filter(
            doctor__owner__isnull=False, expires__gt=now - timedelta(days=7), expires__lte=now,
        ).filter(Q(plan__code="basic") | Q(Exists(settled))).select_related("doctor__owner")
        for term in expired_doctor_terms.iterator():
            notify(
                term.doctor.owner, event="subscription_expired", key=f"doctor-expired:{term.pk}",
                reference=term.pk, when=timezone.localdate(term.expires).isoformat(),
            )
        self.stdout.write(f"Appointment reminders {reminded}, expired terms {expired}.")
