import json
from urllib.parse import unquote

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from directory.models import Doctor
from publishing.models import Setting


class Command(BaseCommand):
    help = "Fill the six screenshot fixtures with matching public WordPress data in development."

    @transaction.atomic
    def handle(self, **options):
        if (
            not settings.DEBUG
            or not Setting.objects.filter(key="preview_notice").exists()
        ):
            raise CommandError("This command requires the local reference fixture.")
        source = json.loads(
            (settings.BASE_DIR / "migration/source/public.json").read_text(
                encoding="utf-8"
            )
        )
        slugs = {d["id"]: unquote(d["slug"]) for d in source["doctor"]}
        mapping = {
            228: "hasna-hosen-akhi",
            252: "anika-nowrin-onti",
            248: "mohammad-shahidullah",
            243: "saifun-nahar",
            231: "tamana-ahmed",
            229: "foyara-tasmim-pami",
        }
        fields = (
            "degrees",
            "designation",
            "experience",
            "gender",
            "languages",
            "about",
            "tags",
            "services",
            "website",
            "min_fee",
            "max_fee",
            "consultation_types",
        )
        for source_id, demo_slug in mapping.items():
            original = Doctor.objects.get(slug=slugs[source_id])
            fixture = Doctor.objects.get(
                slug=demo_slug, reference_photo=f"images/portraits/{demo_slug}.png"
            )
            for field in fields:
                setattr(fixture, field, getattr(original, field))
            fixture.save(update_fields=fields)
        self.stdout.write("Updated the six matched reference fixtures.")
