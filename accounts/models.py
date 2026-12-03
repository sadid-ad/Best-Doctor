from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone


class AccountManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields["role"] = "admin"
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    objects = AccountManager()
    onboarding_plan = models.ForeignKey(
        "billing.Plan", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    class Meta(AbstractUser.Meta):
        permissions = [
            (
                "manage_patient_accounts",
                "Can manage patient contact details and activation in Operations",
            )
        ]

    ROLE_CHOICES = [
        ("patient", "Patient"),
        ("doctor", "Doctor"),
        ("admin", "Admin"),
    ]

    awaiting_activation = models.BooleanField(default=False)
    email_verified = models.BooleanField(default=False)
    phone_verified = models.BooleanField(default=False)
    email = models.EmailField(unique=True)
    role = models.CharField(
        max_length=12,
        choices=ROLE_CHOICES,
        default="patient",
        db_index=True,
    )
    phone = models.CharField(max_length=32, blank=True)
    gender = models.CharField(
        max_length=20,
        blank=True,
        choices=[("Male", "Male"), ("Female", "Female"), ("Other", "Other")],
    )
    date_of_birth = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class PatientProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="patient_profile",
    )
    phone = models.CharField(max_length=32, blank=True)
    gender = models.CharField(
        max_length=20,
        blank=True,
        choices=[("Male", "Male"), ("Female", "Female"), ("Other", "Other")],
    )
    date_of_birth = models.DateField(null=True, blank=True)
    address = models.TextField(blank=True)
    blood_group = models.CharField(max_length=8, blank=True)
    emergency_contact = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"PatientProfile({self.user.username})"


class PhoneOTP(models.Model):
    MAX_ATTEMPTS = 5
    OTP_TTL_SECONDS = 300
    RESEND_COOLDOWN_SECONDS = 60

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="phone_otps",
    )
    phone = models.CharField(max_length=32, db_index=True)
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_locked(self) -> bool:
        return self.attempts >= self.MAX_ATTEMPTS

    def __str__(self):
        return f"PhoneOTP({self.user.username}, {self.phone})"


@receiver(post_save, sender=User)
def ensure_patient_profile(sender, instance, **kwargs):
    if instance.role == "patient":
        PatientProfile.objects.update_or_create(
            user=instance,
            defaults={
                "phone": instance.phone,
                "gender": instance.gender,
                "date_of_birth": instance.date_of_birth,
            },
        )
