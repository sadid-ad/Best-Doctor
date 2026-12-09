from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from directory.models import Chamber, Doctor


class Appointment(models.Model):
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    chamber = models.ForeignKey(Chamber, on_delete=models.PROTECT)
    start = models.DateTimeField()
    priority = models.BooleanField(default=False)
    reminder_sent = models.BooleanField(default=False)
    consultation = models.CharField(max_length=30)
    visit = models.CharField(
        max_length=25,
        choices=[(x, x) for x in ("New patient", "Follow up", "Report show")],
    )
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=32)
    email = models.EmailField(blank=True)
    age = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(0), MaxValueValidator(120)])
    gender = models.CharField(max_length=24, blank=True, choices=[(x, x) for x in ("Female", "Male", "Other", "Prefer not to say")])
    message = models.TextField(blank=True)
    fee = models.PositiveIntegerField(null=True)
    guest_access_hash = models.CharField(max_length=64, null=True, blank=True, unique=True)
    status = models.CharField(
        max_length=15,
        choices=[
            (x, x.title()) for x in ("pending", "confirmed", "cancelled", "completed", "rejected", "no_show")
        ],
        default="pending",
    )

    def __str__(self):
        return f"#{self.pk} · {self.chamber} · {self.start:%Y-%m-%d}"

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["chamber", "start"],
                condition=~models.Q(status__in=["cancelled", "rejected"]),
                name="one_active_chamber_slot",
            )
        ]


class AppointmentPayment(models.Model):
    appointment = models.OneToOneField(Appointment, on_delete=models.PROTECT, related_name="payment")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="BDT")
    hold_until = models.DateTimeField(db_index=True)
    order_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True)
    product_id = models.PositiveBigIntegerField(null=True, blank=True)
    payment_url = models.URLField(max_length=2048, blank=True)
    transaction_id = models.CharField(max_length=120, null=True, blank=True, unique=True)
    method = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, default="pending")
    paid_at = models.DateTimeField(null=True, blank=True)
    received_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    received_currency = models.CharField(max_length=3, blank=True)


class AppointmentPaymentHistory(models.Model):
    payment = models.ForeignKey(AppointmentPayment, on_delete=models.PROTECT, related_name="history")
    status = models.CharField(max_length=24)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    transaction_id = models.CharField(max_length=120, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]
        constraints = [models.UniqueConstraint(
            fields=["payment", "status", "transaction_id"], name="one_appointment_payment_snapshot",
        )]


class AppointmentStatusHistory(models.Model):
    appointment = models.ForeignKey(Appointment, related_name="history", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=15)
    start = models.DateTimeField()
    created = models.DateTimeField(auto_now_add=True)


class Review(models.Model):
    appointment = models.OneToOneField(Appointment, null=True, blank=True, on_delete=models.PROTECT)
    created = models.DateTimeField(null=True, auto_now_add=True)
    communication = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    professionalism = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    waiting_time = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    visit_cost = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    availability = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    doctor = models.ForeignKey(Doctor, related_name="reviews", on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    body = models.TextField(max_length=3000)
    approved = models.BooleanField(default=False)
    reported = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "doctor"], condition=models.Q(appointment__isnull=True), name="one_legacy_patient_review"
            )
        ]


class Favorite(models.Model):
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE)

    class Meta:
        unique_together = ["patient", "doctor"]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    message = models.TextField()
    created = models.DateTimeField(auto_now_add=True)
    event = models.CharField(max_length=40, default="general", db_index=True)
    message_bn = models.TextField(blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    event_key = models.CharField(max_length=120, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "event_key"], name="unique_notification_event"),
        ]


class NotificationDelivery(models.Model):
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="deliveries")
    channel = models.CharField(max_length=10)
    status = models.CharField(max_length=12, default="queued", db_index=True)
    error = models.CharField(max_length=200, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["notification", "channel"], name="unique_notification_channel"),
        ]


class NotificationPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    email = models.BooleanField(default=True)
    whatsapp = models.BooleanField(default=True)
    sms = models.BooleanField(default=True)
    language = models.CharField(max_length=2, choices=[("bn", "বাংলা"), ("en", "English")], default="bn")


class NotificationTemplate(models.Model):
    event = models.CharField(max_length=40, unique=True)
    message = models.TextField()
    message_bn = models.TextField()


class ConsultationSession(models.Model):
    METHOD_CHOICES = [
        ("text_chat", "Text Chat"),
        ("whatsapp", "WhatsApp"),
        ("audio_call", "Audio Call"),
        ("video_call", "Video Call"),
        ("online_meeting", "Online Meeting"),
    ]
    appointment = models.OneToOneField(
        Appointment, related_name="session", on_delete=models.CASCADE
    )
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default="text_chat")
    meeting_url = models.URLField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Session #{self.pk} ({self.get_method_display()})"


class ConsultationMessage(models.Model):
    session = models.ForeignKey(
        ConsultationSession, related_name="messages", on_delete=models.CASCADE
    )
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField(max_length=2000)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]
