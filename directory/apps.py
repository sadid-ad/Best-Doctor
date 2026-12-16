import sys

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed_defaults_after_migrate(sender, **kwargs):
    """Idempotently seed sample doctors and initial admin after migrations."""
    if sender.name != "directory" or "test" in sys.argv:
        return
    from django.core.management import call_command

    call_command("seed_sample_doctors")
    call_command("ensure_admin")


class DirectoryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "directory"

    def ready(self):
        post_migrate.connect(_seed_defaults_after_migrate, sender=self)
