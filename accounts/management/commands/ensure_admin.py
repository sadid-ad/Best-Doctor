import os

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User


class Command(BaseCommand):
    help = "Idempotently create or update an admin superuser from environment variables."

    @transaction.atomic
    def handle(self, *args, **options):
        username = (
            os.getenv("ADMIN_USERNAME")
            or os.getenv("DJANGO_SUPERUSER_USERNAME")
            or ""
        ).strip()
        email = (
            os.getenv("ADMIN_EMAIL")
            or os.getenv("DJANGO_SUPERUSER_EMAIL")
            or ""
        ).strip().lower()
        password = (
            os.getenv("ADMIN_PASSWORD")
            or os.getenv("DJANGO_SUPERUSER_PASSWORD")
            or ""
        )

        if not (username and email and password):
            self.stdout.write("ensure_admin: skipped (env vars not set).")
            return

        user = (
            User.objects.filter(username=username).first()
            or User.objects.filter(email__iexact=email).first()
        )
        created = user is None
        if created:
            user = User(username=username, email=email)
        else:
            user.username = username
            user.email = email

        user.role = "admin"
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.awaiting_activation = False
        user.email_verified = True
        user.set_password(password)
        user.save()

        action = "Created" if created else "Updated"
        self.stdout.write(f"ensure_admin: {action} admin user '{username}'.")
