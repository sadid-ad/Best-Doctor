import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from directory.models import Hospital


class Command(BaseCommand):
    help = "Upsert reviewed hospital records from UTF-8 CSV."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, file, dry_run, **options):
        with open(file, encoding="utf-8-sig", newline="") as stream:
            for n, row in enumerate(csv.DictReader(stream), 2):
                if not row.get("name") or not row.get("slug"):
                    raise CommandError(f"Row {n}: name and slug required.")
                obj, _ = Hospital.objects.get_or_create(
                    slug=row["slug"], defaults={"name": row["name"]}
                )
                for key in (
                    "name",
                    "name_bn",
                    "address",
                    "description",
                    "phone",
                    "email",
                    "website",
                    "kind",
                ):
                    if row.get(key):
                        setattr(obj, key, row[key])
                obj.full_clean()
                obj.save()
        transaction.set_rollback(dry_run)
