from datetime import timedelta
import unicodedata

from django.conf import settings
from .storage import PrivateStorage
from .contact import phone_digits
from django.core.validators import MaxValueValidator
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.urls import reverse

private_storage = PrivateStorage()


def validate_directory_slug(value):
    if not value or any(
        c not in "-_" and unicodedata.category(c)[0] not in "LMN" for c in value
    ):
        raise ValidationError(
            "Use letters, combining marks, numbers, hyphens or underscores."
        )


class Named(models.Model):
    name = models.CharField(max_length=200)
    name_bn = models.CharField(max_length=200, blank=True)
    slug = models.CharField(
        unique=True, max_length=220, validators=[validate_directory_slug]
    )

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        from django.utils.translation import get_language

        language = getattr(self, "_language", None) or get_language()
        return (self.name_bn or self.name) if language.startswith("bn") else self.name


class Division(Named):
    pass


class District(Named):
    division = models.ForeignKey(Division, on_delete=models.PROTECT)


class Upazila(Named):
    district = models.ForeignKey(District, on_delete=models.PROTECT)


class Area(Named):
    upazila = models.ForeignKey(Upazila, on_delete=models.PROTECT)


class Department(Named):
    description = models.TextField(blank=True)


class Specialty(Named):
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="specialties"
    )
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="specialties/", blank=True)


HOSPITAL_CATEGORIES = [
    ("Government Hospital", "Government Hospital"),
    ("Private Hospital", "Private Hospital"),
    ("Medical College Hospital", "Medical College Hospital"),
    ("Specialized Hospital", "Specialized Hospital"),
    ("Diagnostic Center", "Diagnostic Center"),
    ("Clinic", "Clinic"),
    ("Community Hospital", "Community Hospital"),
    ("Eye Hospital", "Eye Hospital"),
    ("Cardiac Hospital", "Cardiac Hospital"),
    ("Cancer Hospital", "Cancer Hospital"),
    ("Dental Hospital", "Dental Hospital"),
    ("Other Specialized Center", "Other Specialized Center"),
]


class Hospital(Named):
    kind = models.CharField(max_length=100, blank=True, choices=HOSPITAL_CATEGORIES)
    address = models.TextField(blank=True)
    location = models.ForeignKey(
        Upazila, null=True, blank=True, on_delete=models.PROTECT
    )
    description = models.TextField(blank=True)
    facilities = models.TextField(blank=True)
    departments = models.ManyToManyField(Specialty, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)
    map_url = models.URLField(blank=True)
    verified = models.BooleanField(default=False)
    logo = models.ImageField(upload_to="hospitals/", blank=True)
    cover = models.ImageField(upload_to="hospitals/", blank=True)


class Doctor(Named):
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    specialty = models.ForeignKey(Specialty, on_delete=models.PROTECT)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="doctors"
    )
    additional_specialties = models.ManyToManyField(
        Specialty, blank=True, related_name="additional_doctors"
    )
    hospital = models.ForeignKey(
        Hospital, on_delete=models.SET_NULL, null=True, blank=True
    )
    location = models.ForeignKey(
        Upazila, on_delete=models.PROTECT, null=True, blank=True
    )
    designation = models.CharField(max_length=300, blank=True)
    degrees = models.TextField(blank=True)
    experience = models.PositiveSmallIntegerField(null=True, blank=True)
    gender = models.CharField(max_length=20, blank=True)
    languages = models.CharField(max_length=200, blank=True)
    about = models.TextField(blank=True)
    qualifications = models.TextField(blank=True)
    career = models.TextField(blank=True)
    tags = models.TextField(blank=True)
    services = models.TextField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    whatsapp = models.CharField(max_length=32, blank=True, validators=[phone_digits])
    website = models.URLField(blank=True)
    photo = models.ImageField(upload_to="portraits/", blank=True)
    whatsapp_access = models.CharField(max_length=8, choices=[(k,k.title()) for k in ("disabled","public","premium")], default="public")
    sub_specialty = models.CharField(max_length=200, blank=True)
    reference_photo = models.CharField(max_length=250, blank=True)
    min_fee = models.PositiveIntegerField(null=True, blank=True)
    max_fee = models.PositiveIntegerField(null=True, blank=True)
    consultation_types = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=12,
        choices=[(s, s.title()) for s in ("pending", "approved", "rejected", "suspended", "inactive")],
        default="pending",
        db_index=True,
    )
    active = models.BooleanField(default=True)
    verified = models.BooleanField(default=False)
    featured = models.BooleanField(default=False)
    views = models.PositiveIntegerField(default=0)
    registration_id = models.CharField(
        max_length=100, unique=True, null=True, blank=True
    )
    review_name = models.CharField(max_length=200, blank=True)
    review_email = models.EmailField(blank=True)
    requested_plan = models.CharField(max_length=12, default="basic")
    review_note = models.TextField(blank=True, help_text="Admin correction request or rejection reason.")
    review_note_type = models.CharField(max_length=16, blank=True, choices=[("correction", "Correction requested"), ("rejection", "Rejection reason")])
    review_note_updated = models.DateTimeField(null=True, blank=True)
    document = models.FileField(
        storage=private_storage, upload_to="verification/", blank=True
    )
    seo_title = models.CharField(max_length=200, blank=True)
    seo_description = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    @classmethod
    def public(cls):
        from billing.models import Subscription, WooDoctorOrder

        # Basic and legacy listings are free. Paid onboarding listings need a current term.
        granted = Subscription.active().filter(doctor_id=models.OuterRef("pk"))
        paid_checkout = WooDoctorOrder.objects.filter(
            request__doctor_id=models.OuterRef("pk"), requires_profile_review=True
        )
        paid_onboarding = models.Q(
            requested_plan__in=("standard", "pro"), owner__onboarding_plan__code__in=("standard", "pro")
        ) | models.Exists(paid_checkout)
        return cls.objects.filter(status="approved", active=True).filter(
            models.Q(owner__isnull=True) | models.Q(owner__is_active=True)
        ).filter(
            ~paid_onboarding | models.Exists(granted)
        ).select_related(
            "specialty", "hospital", "location"
        )

    def get_absolute_url(self):
        return reverse("doctor", args=[self.slug])

    def awaiting_woo_payment(self):
        from billing.models import WooDoctorOrder

        return bool(self.pk and WooDoctorOrder.objects.filter(
            request__doctor_id=self.pk, request__subscription__isnull=True,
            request__status="pending", requires_profile_review=True,
        ).exclude(status="settled").exists())

    def clean(self):
        super().clean()
        if self.status in ("pending", "approved") and self.awaiting_woo_payment():
            raise ValidationError({"status": "The WooCommerce payment must be verified before review."})


class Chamber(models.Model):
    doctor = models.ForeignKey(
        Doctor, related_name="chambers", on_delete=models.CASCADE
    )
    hospital = models.ForeignKey(
        Hospital, on_delete=models.PROTECT, blank=True, null=True
    )
    name = models.CharField(max_length=200)
    clinic_name = models.CharField(max_length=200, blank=True)
    address = models.TextField()
    phone = models.CharField(max_length=32, blank=True)
    fee = models.PositiveIntegerField(null=True, blank=True)

    area = models.ForeignKey(Area, on_delete=models.PROTECT, null=True, blank=True)
    location = models.ForeignKey(Upazila, on_delete=models.PROTECT, null=True, blank=True)
    map_url = models.URLField(blank=True)
    instructions = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    whatsapp = models.CharField(max_length=32, blank=True, validators=[phone_digits])
    whatsapp_access = models.CharField(max_length=8, choices=[(k,k.title()) for k in ("disabled","public","premium")], default="disabled")

    def __str__(self):
        return self.name

    def __str__(self):
        from publishing.i18n import get_lang
        from django.utils.translation import get_language

        language = getattr(self, "_language", None) or get_language()
        if language != "bn":
            return self.name
        return getattr(self, "name_bn", None) or self.name

    def clean(self):
        super().clean()
        if self.doctor_id and self.active:
            from django.db import transaction
            from .chambers import validate_capacity

            doctor = self.doctor
            if transaction.get_connection().in_atomic_block:
                doctor = Doctor.objects.select_for_update().get(pk=self.doctor_id)
            try:
                validate_capacity(doctor, self, self.active)
            except ValidationError as error:
                raise ValidationError({"active": error.messages}) from error

    @property
    def facility_name(self):
        return self.clinic_name or (self.hospital.name if self.hospital_id else self.name)

    @property
    def effective_location(self):
        return self.location or (self.hospital.location if self.hospital_id else None) or self.doctor.location

    @property
    def consultation_fee(self):
        return self.fee if self.fee is not None else self.doctor.min_fee

    def available(self, when):
        local = timezone.localtime(when)
        if not self.active or any(closure.date == local.date() for closure in self.closures.all()):
            return False
        if any(row.date == local.date() for row in self.doctor.leave_dates.all()):
            return False
        day, clock = local.weekday(), local.time()
        for slot in self.schedules.all():
            if slot.opens < slot.closes:
                if day == slot.weekday and slot.opens <= clock < slot.closes:
                    return True
            elif (day == slot.weekday and clock >= slot.opens) or (
                (local - timedelta(days=1)).weekday() == slot.weekday
                and clock < slot.closes
            ):
                return True
        return False

    @property
    def open_now(self):
        return self.available(timezone.now())


class Closure(models.Model):
    chamber = models.ForeignKey(
        Chamber, related_name="closures", on_delete=models.CASCADE
    )
    date = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["chamber", "date"], name="one_closure_per_date"
            )
        ]


class Schedule(models.Model):
    chamber = models.ForeignKey(
        Chamber, on_delete=models.CASCADE, related_name="schedules"
    )
    weekday = models.PositiveSmallIntegerField(validators=[MaxValueValidator(6)])
    opens = models.TimeField()
    closes = models.TimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(opens=models.F("closes")),
                name="schedule_distinct_times",
            ),
            models.CheckConstraint(
                condition=models.Q(weekday__lte=6), name="schedule_valid_day"
            ),
        ]


class ProfileChange(models.Model):
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE)
    changes = models.JSONField()
    photo = models.FileField(
        storage=private_storage, upload_to="profile-changes/", blank=True
    )
    created = models.DateTimeField(auto_now_add=True)


class OwnershipClaim(models.Model):
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE)
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    registration_number = models.CharField(max_length=100)
    evidence = models.TextField(max_length=3000)
    status = models.CharField(
        max_length=10,
        default="pending",
        choices=[(x, x.title()) for x in ("pending", "approved", "rejected")],
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["applicant", "doctor"],
                condition=models.Q(status="pending"),
                name="one_pending_claim",
            )
        ]


class MedicalTerm(Named):
    synonyms = models.TextField(blank=True, help_text="Comma-separated search terms in English or Bengali.")
    urgent = models.BooleanField(default=False)
    specialties = models.ManyToManyField(Specialty, blank=True)
    class Meta(Named.Meta):
        abstract = True


class Symptom(MedicalTerm):
    pass


class Disease(MedicalTerm):
    symptoms = models.ManyToManyField(Symptom, blank=True)


class DoctorLeave(models.Model):
    doctor = models.ForeignKey(Doctor, related_name="leave_dates", on_delete=models.CASCADE)
    date = models.DateField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["doctor","date"],name="one_doctor_leave_date")]


class DoctorProfileCompletion(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    doctor = models.OneToOneField(
        Doctor, null=True, blank=True, on_delete=models.CASCADE, related_name="profile_completion"
    )
    details = models.JSONField(default=dict, blank=True)
    bmdc_number = models.CharField(max_length=100, unique=True, null=True, blank=True)
    portrait = models.FileField(storage=private_storage, upload_to="profile-drafts/", blank=True)
    certificate = models.FileField(storage=private_storage, upload_to="profile-drafts/", blank=True)
    registration_certificate = models.FileField(storage=private_storage, upload_to="profile-drafts/", blank=True)
    supporting_documents = models.FileField(storage=private_storage, upload_to="profile-drafts/", blank=True)
