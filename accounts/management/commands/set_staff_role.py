from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User


class Command(BaseCommand):
    help = "Assign an existing active account the Best Doctor admin role."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("role", choices=["admin"])

    @transaction.atomic
    def handle(self, username, role, **options):
        try:
            user = User.objects.select_for_update().get(
                username=username, is_active=True, is_superuser=False
            )
        except User.DoesNotExist as exc:
            raise CommandError("Choose an active non-superuser account.") from exc
        label = "Best Doctor admin"
        group, _ = Group.objects.get_or_create(name=label)
        permissions = Permission.objects.filter(
            content_type__app_label__in=[
                "directory",
                "care",
                "publishing",
                "billing",
            ]
        ) | Permission.objects.filter(
            content_type__app_label="accounts",
            codename__in=[
                "view_user",
                "change_user",
                "view_patientprofile",
                "change_patientprofile",
                "manage_patient_accounts",
            ],
        )
        group.permissions.set(permissions)
        Group.objects.filter(name="Best Doctor moderator").delete()
        user.groups.add(group)
        user.role, user.is_staff = "admin", True
        user.save(update_fields=["role", "is_staff"])
        self.stdout.write(f"Assigned {username} to {label}.")
