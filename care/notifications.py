from datetime import timedelta
from string import Template

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .channels import SMSClient, WhatsAppBusinessClient
from .models import Notification, NotificationDelivery, NotificationPreference, NotificationTemplate


CHANNELS = ("email", "whatsapp", "sms")
DEFAULTS = {
    "general": ("You have a new dashboard update.", "আপনার ড্যাশবোর্ডে নতুন তথ্য রয়েছে।"),
    "doctor_registered": ("Doctor account registered (#$reference).", "ডাক্তার অ্যাকাউন্ট নিবন্ধিত হয়েছে (#$reference)।"),
    "profile_submitted": ("Doctor profile #$reference was submitted.", "ডাক্তারের প্রোফাইল #$reference জমা হয়েছে।"),
    "profile_corrections_requested": ("Corrections were requested for doctor profile #$reference.", "Corrections were requested for doctor profile #$reference."),
    "profile_approved": ("Doctor profile #$reference was approved.", "ডাক্তারের প্রোফাইল #$reference অনুমোদিত হয়েছে।"),
    "profile_rejected": ("Doctor profile #$reference was rejected.", "ডাক্তারের প্রোফাইল #$reference প্রত্যাখ্যাত হয়েছে।"),
    "account_activity": ("An administrative account update was recorded (#$reference).", "অ্যাকাউন্ট সংশ্লিষ্ট একটি প্রশাসনিক পরিবর্তন নথিভুক্ত হয়েছে (#$reference)।"),
    "appointment_booked": ("Appointment #$reference was booked for $when.", "অ্যাপয়েন্টমেন্ট #$reference বুক করা হয়েছে। সময় $when।"),
    "appointment_confirmed": ("Appointment #$reference is confirmed for $when.", "অ্যাপয়েন্টমেন্ট #$reference নিশ্চিত হয়েছে। সময় $when।"),
    "appointment_cancelled": ("Appointment #$reference was cancelled.", "অ্যাপয়েন্টমেন্ট #$reference বাতিল হয়েছে।"),
    "doctor_cancelled": ("A doctor cancelled appointment #$reference.", "ডাক্তার অ্যাপয়েন্টমেন্ট #$reference বাতিল করেছেন।"),
    "appointment_updated": ("Appointment #$reference was updated. Check your dashboard.", "অ্যাপয়েন্টমেন্ট #$reference আপডেট হয়েছে। ড্যাশবোর্ড দেখুন।"),
    "appointment_reminder": ("Appointment reminder: #$reference at $when (Bangladesh time).", "অ্যাপয়েন্টমেন্টের স্মরণিকা #$reference। সময় $when (বাংলাদেশ সময়)।"),
    "payment_new": ("A payment record was created (#$reference).", "নতুন পেমেন্ট রেকর্ড তৈরি হয়েছে (#$reference)।"),
    "payment_success": ("Payment #$reference was confirmed.", "পেমেন্ট #$reference নিশ্চিত হয়েছে।"),
    "payment_failed": ("Payment #$reference needs attention.", "পেমেন্ট #$reference পর্যালোচনা করা প্রয়োজন।"),
    "subscription_expiring": ("Subscription #$reference expires on $when.", "সাবস্ক্রিপশন #$reference এর মেয়াদ শেষ হবে $when তারিখে।"),
    "subscription_expired": ("Subscription #$reference has expired.", "সাবস্ক্রিপশন #$reference এর মেয়াদ শেষ হয়েছে।"),
}


@transaction.atomic
def notify(user, message=None, *, event="general", key=None, reference="", when=""):
    default_en, default_bn = DEFAULTS[event]
    custom = NotificationTemplate.objects.filter(event=event).first()
    values = {"reference": reference, "when": when}
    english = Template(custom.message if custom else default_en).safe_substitute(values)
    bangla = Template(custom.message_bn if custom else default_bn).safe_substitute(values)
    fields = {"event": event, "message": message or english, "message_bn": bangla if message is None else ""}
    if key:
        row, created = Notification.objects.get_or_create(user=user, event_key=key, defaults=fields)
        if not created:
            return row
    else:
        row = Notification.objects.create(user=user, **fields)
    NotificationDelivery.objects.bulk_create([
        NotificationDelivery(notification=row, channel=channel) for channel in CHANNELS
    ])
    return row


def notify_admins(event, **values):
    for user in get_user_model().objects.filter(role="admin", is_active=True, is_staff=True).iterator():
        notify(user, event=event, **values)


def profile_submitted(doctor):
    values = {"key": f"doctor-profile:{doctor.pk}", "reference": doctor.pk}
    notify(doctor.owner, event="profile_submitted", **values)
    notify_admins("profile_submitted", **values)


def payment_notice(kind, record_id, event, user=None):
    values = {"key": f"{kind}:{record_id}:{event}", "reference": record_id}
    if user:
        notify(user, event=event, **values)
    notify_admins(event, **values)


def deliver_one(row):
    notification = row.notification
    user = notification.user
    rejection_notice = notification.event == "profile_rejected" and user.role == "doctor"
    if not user.is_active and not rejection_notice:
        return "skipped", "Recipient account is inactive."
    prefs = getattr(user, "notificationpreference", None) or NotificationPreference()
    if not getattr(prefs, row.channel):
        return "skipped", "Channel disabled in preferences."
    message = (notification.message_bn or notification.message) if prefs.language == "bn" else notification.message
    if row.channel == "email":
        if not user.email or (rejection_notice and not user.is_active and not user.email_verified):
            return "skipped", "No eligible email address."
        if "console" in settings.EMAIL_BACKEND or "dummy" in settings.EMAIL_BACKEND:
            return "skipped", "Email backend does not deliver messages."
        subject = "বেস্ট ডক্টর্স বিজ্ঞপ্তি" if prefs.language == "bn" else "BEST DOCTORS notification"
        return ("sent", "") if send_mail(subject, message, None, [user.email]) else ("failed", "Email backend did not accept the message.")
    if not user.phone_verified or not user.phone:
        return "skipped", "No verified phone number."
    client = WhatsAppBusinessClient() if row.channel == "whatsapp" else SMSClient()
    if not client.is_configured():
        return "skipped", "Provider not configured."
    result = client.send_notification(user.phone, message, prefs.language) if row.channel == "whatsapp" else client.send_sms(user.phone, message)
    return ("sent", "") if result.sent else ("failed", "Provider rejected the message.")


def dispatch_queued(limit=200):
    # Interrupted deliveries need operator review because the provider may have accepted them.
    now = timezone.now()
    NotificationDelivery.objects.filter(status="sending", updated__lt=now-timedelta(minutes=15)).update(
        status="unknown", error="Delivery interrupted before provider acknowledgment.", updated=now,
    )
    pending = list(NotificationDelivery.objects.filter(status="queued").order_by("pk").values_list("pk", flat=True)[:limit])
    for pk in pending:
        if not NotificationDelivery.objects.filter(pk=pk, status="queued").update(status="sending", updated=timezone.now()):
            continue
        row = NotificationDelivery.objects.select_related("notification__user__notificationpreference").filter(pk=pk).first()
        if row is None:
            continue
        try:
            status, error = deliver_one(row)
        except Exception:
            status, error = "failed", "Provider connection or delivery error."
        NotificationDelivery.objects.filter(pk=pk, status="sending").update(
            status=status, error=error, updated=timezone.now(),
        )
    return len(pending)
