from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User


class Command(BaseCommand):
    help = "Assign an existing active account a Best Doctor operations role."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("role", choices=["admin", "moderator"])

    @transaction.atomic
    def handle(self, username, role, **options):
        try:
            user = User.objects.select_for_update().get(
                username=username, is_active=True, is_superuser=False
            )
        except User.DoesNotExist as exc:
            raise CommandError("Choose an active non-superuser account.") from exc
        label = "Best Doctor " + role
        group, _ = Group.objects.get_or_create(name=label)
        if role == "admin":
            permissions = Permission.objects.filter(
                content_type__app_label__in=[
                    "directory",
                    "care",
                    "publishing",
                    "billing",
                ]
            )
            # Passwords, Django privilege assignment and superuser creation remain with a superuser.
            permissions = permissions | Permission.objects.filter(
                content_type__app_label="accounts", codename__in=["view_user","manage_patient_accounts"]
            )
        else:
            permissions = Permission.objects.filter(
                content_type__app_label="directory",
                codename__in=[
                    "view_doctor",
                    "change_doctor",
                    "view_ownershipclaim",
                    "change_ownershipclaim",
                ],
            )
            permissions = permissions | Permission.objects.filter(
                content_type__app_label="care",
                codename__in=["view_review", "change_review"],
            )
        group.permissions.set(permissions)
        user.groups.remove(
            *Group.objects.filter(
                name__in=["Best Doctor admin", "Best Doctor moderator"]
            )
        )
        user.groups.add(group)
        user.role, user.is_staff = role, True
        user.save(update_fields=["role", "is_staff"])
        self.stdout.write(f"Assigned {username} to {label}.")
