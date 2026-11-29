from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Meta(AbstractUser.Meta):
        permissions = [("manage_patient_accounts","Can manage patient contact details and activation in Operations")]

    awaiting_activation = models.BooleanField(default=False)
    email = models.EmailField(unique=True)
    role = models.CharField(
        max_length=12,
        choices=[(x, x.title()) for x in ("patient", "doctor", "moderator", "admin")],
        default="patient",
    )
    phone = models.CharField(max_length=32, blank=True)
    gender = models.CharField(
        max_length=20,
        blank=True,
        choices=[("Male", "Male"), ("Female", "Female"), ("Other", "Other")],
    )
    date_of_birth = models.DateField(null=True, blank=True)
