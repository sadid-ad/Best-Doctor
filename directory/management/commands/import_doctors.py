import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from directory.models import Doctor, Specialty


class Command(BaseCommand):
    help = "Upsert a UTF-8 doctor CSV as pending listings. See docs/MIGRATION.md."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, file, dry_run, **options):
        count = 0
        with open(file, encoding="utf-8-sig", newline="") as stream:
            for n, row in enumerate(csv.DictReader(stream), 2):
                if not all(row.get(k) for k in ("slug", "name", "specialty_slug")):
                    raise CommandError(
                        f"Row {n}: slug, name and specialty_slug are required."
                    )
                try:
                    specialty = Specialty.objects.get(slug=row["specialty_slug"])
                except Specialty.DoesNotExist:
                    raise CommandError(f"Row {n}: unknown specialty.")
                doctor, _ = Doctor.objects.get_or_create(
                    slug=row["slug"],
                    defaults={"name": row["name"], "specialty": specialty},
                )
                doctor.specialty = specialty
                for field in (
                    "name",
                    "name_bn",
                    "degrees",
                    "designation",
                    "about",
                    "tags",
                    "services",
                    "website",
                    "phone",
                    "whatsapp",
                    "experience",
                    "min_fee",
                    "max_fee",
                ):
                    if row.get(field):
                        setattr(doctor, field, row[field])
                doctor.status = "pending"
                doctor.verified = False
                doctor.full_clean()
                doctor.save()
                count += 1
        transaction.set_rollback(dry_run)
        self.stdout.write(f"Validated {count} doctors. Dry run: {dry_run}")
