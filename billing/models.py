from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Now
from django.conf import settings
from django.utils import timezone
from directory.models import Doctor


class Plan(models.Model):
    code = models.SlugField(unique=True)
    label = models.CharField(max_length=100)
    label_bn = models.CharField("Name (Bangla)", max_length=100, blank=True)
    chamber_limit = models.PositiveSmallIntegerField(null=True, blank=True)
    monthly_usd = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    monthly_bdt = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    display_currency = models.CharField(
        max_length=3, choices=[("USD", "USD"), ("BDT", "BDT")], default="USD",
        help_text="Catalogue display currency. WooCommerce checkout charges in USD.",
    )
    term_months = models.PositiveSmallIntegerField(
        "Billing duration (months)", default=1,
        validators=[MinValueValidator(1), MaxValueValidator(36)],
    )
    benefits_en = models.TextField(
        "Benefits (English)", blank=True,
        help_text="One benefit per line. Leave blank to use the defaults. The chamber limit is shown separately.",
    )
    benefits_bn = models.TextField(
        "Benefits (Bangla)", blank=True,
        help_text="One benefit per line. Leave blank to use the defaults. The chamber limit is shown separately.",
    )

    def __str__(self):
        return self.label

    def clean(self):
        super().clean()
        if (self.code != "basic" and self.display_currency == "BDT"
                and (self.monthly_bdt is None or self.monthly_bdt <= 0)):
            raise ValidationError({"monthly_bdt": "Enter a positive BDT price to display this plan in BDT."})

    @property
    def checkout_total_usd(self):
        return self.monthly_usd * self.term_months if self.monthly_usd is not None else None


class Subscription(models.Model):
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    starts = models.DateTimeField()
    expires = models.DateTimeField()

    @classmethod
    def active(cls):
        now = Now()
        settled = Payment.objects.filter(
            subscription_id=models.OuterRef("pk"), status="settled"
        )
        return cls.objects.filter(starts__lte=now, expires__gt=now).filter(
            models.Q(plan__code="basic") | models.Q(models.Exists(settled))
        )


class Payment(models.Model):
    subscription = models.ForeignKey(Subscription, on_delete=models.PROTECT)
    reference = models.CharField(max_length=120, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="BDT")
    status = models.CharField(
        max_length=20,
        choices=[(x, x) for x in ("pending", "settled", "failed", "refunded")],
        default="pending",
    )


class PlanRequest(models.Model):
    quoted_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    checkout_reference = models.CharField(max_length=120, blank=True)
    subscription = models.OneToOneField(
        Subscription, on_delete=models.PROTECT, null=True, blank=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    months = models.PositiveSmallIntegerField()
    created = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=16,
        choices=[(x, x.title()) for x in ("pending", "processed", "declined")],
        default="pending",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["doctor"],
                condition=models.Q(status="pending"),
                name="one_pending_plan_request",
            )
        ]


class WooDoctorOrder(models.Model):
    request = models.OneToOneField(PlanRequest, on_delete=models.PROTECT, related_name="woo_order")
    order_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True)
    product_id = models.PositiveBigIntegerField(null=True, blank=True)
    payment_url = models.URLField(max_length=2048, blank=True)
    status = models.CharField(max_length=12, default="pending")
    transaction_id = models.CharField(max_length=120, null=True, blank=True, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    payment_method = models.CharField(max_length=80, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    requires_profile_review = models.BooleanField(default=True)


class WooDoctorPaymentEvent(models.Model):
    """Immutable status snapshots received from the authoritative WooCommerce API."""
    order = models.ForeignKey(WooDoctorOrder, on_delete=models.PROTECT, related_name="history")
    status = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    transaction_id = models.CharField(max_length=120, blank=True)
    payment_method = models.CharField(max_length=80, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["occurred_at", "pk"]
        constraints = [models.UniqueConstraint(
            fields=["order", "status", "transaction_id"], name="one_woo_doctor_event_snapshot",
        )]


class PatientPlan(models.Model):
    label = models.CharField(max_length=100, unique=True)
    price_bdt = models.DecimalField(max_digits=10, decimal_places=2)
    days = models.PositiveIntegerField()
    active = models.BooleanField(default=True)
    booking = models.BooleanField(default=True)
    availability = models.BooleanField(default=True)
    history = models.BooleanField(default=True)
    direct_contact = models.BooleanField(default=True)
    enhanced_profile = models.BooleanField(default=True)
    priority = models.BooleanField(default=False)
    support = models.BooleanField(default=True)
    instructions = models.TextField(help_text="Merchant payment instructions shown to patients.")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(price_bdt__gt=0, days__gt=0), name="positive_patient_terms")
        ]

    def __str__(self):
        return self.label


class PatientPayment(models.Model):
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    plan = models.ForeignKey(PatientPlan, on_delete=models.PROTECT)
    reference = models.CharField(max_length=120)
    provider = models.CharField(max_length=20, choices=[(k,k) for k in ("Bank","bKash","Nagad","SSLCommerz","Stripe")])
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    days = models.PositiveIntegerField()
    status = models.CharField(max_length=12, default="pending", choices=[(k,k.title()) for k in ("pending","settled","failed","refunded")])
    created = models.DateTimeField(auto_now_add=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT, null=True)
    reviewed = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider","reference"], condition=models.Q(status__in=["settled","refunded"]), name="one_settled_patient_receipt")]
        ordering = ["-created"]


class PatientSubscription(models.Model):
    expiry_notified = models.BooleanField(default=False)
    payment = models.OneToOneField(PatientPayment, on_delete=models.PROTECT)
    starts = models.DateTimeField(db_index=True)
    expires = models.DateTimeField(db_index=True)

    @property
    def status(self) -> str:
        now = timezone.now()
        if self.payment.status != "settled":
            return "revoked"
        if self.starts > now:
            return "scheduled"
        return "active" if now < self.expires else "expired"


class PaymentTransaction(models.Model):
    payment = models.ForeignKey(PatientPayment, on_delete=models.PROTECT, related_name="transactions")
    status = models.CharField(max_length=12)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)


class PaymentGatewaySetting(models.Model):
    CODE_CHOICES = [
        ("bkash", "bKash"),
        ("nagad", "Nagad"),
        ("rocket", "Rocket"),
        ("visa", "Visa Card"),
    ]
    code = models.CharField(max_length=24, unique=True, choices=CODE_CHOICES)
    label = models.CharField(max_length=60)
    account_name = models.CharField(max_length=120, blank=True)
    account_number = models.CharField(max_length=64, blank=True)
    account_type = models.CharField(max_length=40, blank=True)
    gateway_note = models.CharField(max_length=200, blank=True)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.label} ({'Enabled' if self.enabled else 'Disabled'})"


def active_payment_methods():
    rows = list(PaymentGatewaySetting.objects.all())
    if not rows:
        return [
            {"code": code, "label": label, "account_name": "", "account_number": "", "account_type": "", "gateway_note": ""}
            for code, label in (("visa", "Visa Card"), ("bkash", "bKash"), ("nagad", "Nagad"), ("rocket", "Rocket"))
        ]
    return [
        {
            "code": r.code,
            "label": r.label,
            "account_name": r.account_name,
            "account_number": r.account_number,
            "account_type": r.account_type,
            "gateway_note": r.gateway_note,
        }
        for r in rows if r.enabled
    ]
