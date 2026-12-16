import os

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User

DEFAULT_ADMIN_EMAIL = "shadidaldeen@gmail.com"
DEFAULT_ADMIN_PASSWORD = "123456789"


class Command(BaseCommand):
    help = "Idempotently create the initial admin superuser without resetting existing passwords."

    @transaction.atomic
    def handle(self, *args, **options):
        email = (
            os.getenv("ADMIN_EMAIL")
            or os.getenv("DJANGO_SUPERUSER_EMAIL")
            or DEFAULT_ADMIN_EMAIL
        ).strip().lower()
        username = (
            os.getenv("ADMIN_USERNAME")
            or os.getenv("DJANGO_SUPERUSER_USERNAME")
            or email.split("@")[0]
        ).strip()
        password = (
            os.getenv("ADMIN_PASSWORD")
            or os.getenv("DJANGO_SUPERUSER_PASSWORD")
            or DEFAULT_ADMIN_PASSWORD
        )

        if not (username and email and password):
            self.stdout.write("ensure_admin: skipped (credentials incomplete).")
            return

        existing = (
            User.objects.filter(email__iexact=email).first()
            or User.objects.filter(username=username).first()
        )
        if existing is not None:
            # Never overwrite an existing admin's password on startup or re-seed.
            self.stdout.write(f"ensure_admin: admin user '{existing.username}' already exists (unchanged).")
            return

        user = User(
            username=username,
            email=email,
            role="admin",
            is_staff=True,
            is_superuser=True,
            is_active=True,
            awaiting_activation=False,
            email_verified=True,
        )
        user.set_password(password)
        user.save()

        self.stdout.write(self.style.SUCCESS(f"ensure_admin: Created initial admin user '{username}'."))
